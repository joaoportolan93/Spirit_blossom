"""
Serviços e seletores de feed cronológico, Explorar e Para Você (ADR-N2 / Wave 11b).
"""

from __future__ import annotations

import random
import unicodedata
import uuid
from datetime import timedelta
from typing import Any, Optional

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from core.models import Block, FeedFeedback, Follow, Post, PostImpression, UserProfile
from core.services.feature_flags import is_feature_enabled
from core.services.feed_client import fetch_for_you_from_rust
from core.services.feed_constants import (
    CANDIDATE_WINDOW_DAYS,
    CONTROL_SLICE_RATIO,
    FEED_WEIGHTS_VERSION,
    FOR_YOU_SESSION_POOL_SIZE,
    FOR_YOU_SESSION_TTL_SECONDS,
    LESS_AUTHOR_HALFLIFE_DAYS,
    LESS_AUTHOR_MAX_AGE_DAYS,
    LESS_AUTHOR_MIN_FACTOR,
    MAX_EXPLANATION_LENGTH,
    MAX_IMPRESSIONS_BATCH,
    REFERENCE_WINDOW_DAYS,
    SEEN_DEDUP_DAYS,
    get_public_feed_parameters,
)
from core.services.feed_ranking import rank_for_you_detailed
from core.utils.visibility import is_user_blocked, visible_feed_posts_for, visible_posts_for


def get_following_feed(*, user, cursor: str | None = None, limit: int = 20) -> QuerySet:
    """
    Feed cronológico dos usuários que `user` segue + suas próprias publicações.
    Keyset pagination: id < cursor ORDER BY id DESC.

    Raises:
        ValueError: cursor inválido (não é UUID válido).
    """
    qs = visible_feed_posts_for(user)

    # Restringe ao feed de "seguindo" incluindo os próprios posts do usuário
    following_ids = Follow.objects.filter(
        follower=user,
        status=Follow.Status.ACTIVE,
    ).values("followed_id")
    qs = qs.filter(Q(author=user) | Q(author__in=following_ids))

    # Keyset pagination por UUID (UUIDv7 é ordenável por tempo)
    if cursor is not None:
        try:
            cursor_uuid = uuid.UUID(cursor)
        except (ValueError, AttributeError):
            raise ValueError("Cursor de feed inválido.")
        qs = qs.filter(id__lt=cursor_uuid)

    return qs.order_by("-id")[:limit]


def get_explore_feed(
    *,
    user,
    cursor: str | None = None,
    limit: int = 20,
    hashtag: str | None = None,
) -> QuerySet:
    """
    Feed Explorar: posts públicos de qualquer autor, cronológico por keyset.
    Exclui autores bloqueados em ambas as direções e silenciados (ADR-N22).
    Suporta filtro opcional por hashtag (?hashtag=tag).
    Centralizado via visible_feed_posts_for (ADR-N21 / ADR-N24).

    Raises:
        ValueError: cursor inválido.
    """
    qs = (
        visible_feed_posts_for(user)
        .filter(visibility=Post.Visibility.PUBLIC)
        .exclude(author__profile__is_private=True)
    )

    if hashtag is not None and hashtag.strip():
        clean_tag = unicodedata.normalize("NFC", hashtag).lstrip("#").strip().lower()
        if not clean_tag:
            return qs.none()
        qs = qs.filter(hashtags__name=clean_tag)

    if cursor is not None:
        try:
            cursor_uuid = uuid.UUID(cursor)
        except (ValueError, AttributeError):
            raise ValueError("Cursor de Explorar inválido.")
        qs = qs.filter(id__lt=cursor_uuid)

    return qs.order_by("-id")[:limit]


def _user_feed_version_key(user_id) -> str:
    return f"feed:foryou:ver:{user_id}"


def _get_user_feed_version(user_id) -> int:
    ver_key = _user_feed_version_key(user_id)
    cache.add(ver_key, 1, timeout=None)
    return int(cache.get(ver_key) or 1)


def _user_feed_control_key(user_id) -> str:
    return f"feed:foryou:ctrl:{user_id}"


def invalidate_user_feed_cache(user_id) -> int:
    """
    Invalida a sessão do feed "Para Você" de um usuário em O(1) rotacionando/incrementando
    a chave de versão `feed:foryou:ver:<user_id>` e limpando eventual fatia de controle.
    """
    cache.delete(_user_feed_control_key(user_id))
    ver_key = _user_feed_version_key(user_id)
    if cache.add(ver_key, 2, timeout=None):
        return 2
    try:
        return int(cache.incr(ver_key))
    except (ValueError, TypeError, NotImplementedError):
        cur = int(cache.get(ver_key) or 1)
        new_ver = cur + 1
        cache.set(ver_key, new_ver, timeout=None)
        return new_ver


def _get_hidden_post_ids(user, candidate_ids: Optional[list[uuid.UUID]] = None) -> set[uuid.UUID]:
    qs = FeedFeedback.objects.filter(
        user=user,
        feedback_type__in=(
            FeedFeedback.FeedbackType.HIDE_POST,
            FeedFeedback.FeedbackType.LESS_SIMILAR,
        ),
    )
    if candidate_ids is not None:
        str_ids = [str(cid) for cid in candidate_ids]
        qs = qs.filter(Q(post_id__in=candidate_ids) | Q(post_id__isnull=True, value__in=str_ids))
    hidden: set[uuid.UUID] = set()
    for pid, val in qs.values_list("post_id", "value"):
        if pid is not None:
            hidden.add(pid)
        elif val:
            try:
                hidden.add(uuid.UUID(val))
            except (ValueError, TypeError, AttributeError):
                continue
    return hidden


def get_for_you_feed(*, user, cursor: str | None = None, limit: int = 20) -> dict[str, Any]:
    """
    Orquestra o feed "Para Você" no padrão Skeleton vs. Hydration (docs/api/feed-contract.json):
    - Opt-out LGPD D1 (algorithmic_feed_enabled=False): entrega modo cronológico não-perfilado.
    - Modo algorítmico: tenta Rust (`fetch_for_you_from_rust`) quando habilitado e cai em
      fallback transparente para `rank_for_you_detailed`.
    - Sessão cacheada por `user.id` e versão (`feed:foryou:sess:<user_id>:<sid>`, TTL 600s),
      fatia de controle ~2% (nunca exposta no payload JSON) e revalidação de visibilidade e
      `hide_post` na leitura de toda página.
    """
    clamped_limit = max(1, min(int(limit), 50))
    if user is None or getattr(user, "is_anonymous", True):
        return {"items": [], "next_cursor": None}

    enabled = (
        UserProfile.objects.filter(user=user)
        .values_list("algorithmic_feed_enabled", flat=True)
        .first()
    )

    # Opt-out D1: cronológico não-perfilado sem Rust, sem ranker e sem is_control
    if enabled is False:
        qs = visible_feed_posts_for(user)
        hidden_ids = _get_hidden_post_ids(user)
        if hidden_ids:
            qs = qs.exclude(id__in=hidden_ids)

        if cursor is not None:
            if not isinstance(cursor, str):
                raise ValueError("Cursor de feed inválido.")
            try:
                cursor_uuid = uuid.UUID(cursor)
            except (ValueError, TypeError, AttributeError):
                raise ValueError("Cursor de feed inválido.")
            qs = qs.filter(id__lt=cursor_uuid)

        rows = list(qs.order_by("-id")[: clamped_limit + 1])
        has_more = len(rows) > clamped_limit
        page_rows = rows[:clamped_limit]
        items = [
            {
                "post_id": str(p.id),
                "reason": "explore",
                "cursor": None if (not has_more and idx == len(page_rows) - 1) else str(p.id),
            }
            for idx, p in enumerate(page_rows)
        ]
        next_cursor = str(page_rows[-1].id) if has_more and page_rows else None
        return {"items": items, "next_cursor": next_cursor}

    # Modo algorítmico
    current_ver = _get_user_feed_version(user.id)
    sid: Optional[str] = None
    offset = 0

    if cursor is not None:
        if not isinstance(cursor, str):
            raise ValueError("Cursor de feed inválido.")
        parts = cursor.split(":")
        if len(parts) != 2 or not (parts[1].isascii() and parts[1].isdigit()):
            raise ValueError("Cursor de feed inválido.")
        try:
            sid = str(uuid.UUID(parts[0]))
            offset = int(parts[1])
        except (ValueError, TypeError, AttributeError):
            raise ValueError("Cursor de feed inválido.")

    session_data: Optional[dict[str, Any]] = None
    if sid is not None:
        sess_key = f"feed:foryou:sess:{user.id}:{sid}"
        candidate_session = cache.get(sess_key)
        if (
            isinstance(candidate_session, dict)
            and candidate_session.get("version") == current_ver
            and isinstance(candidate_session.get("items"), list)
        ):
            session_data = candidate_session
        else:
            sid = None
            offset = 0

    if session_data is None:
        sid = str(uuid.uuid4())
        offset = 0
        is_control = random.random() < CONTROL_SLICE_RATIO

        if is_control:
            qs = visible_feed_posts_for(user)
            hidden_ids = _get_hidden_post_ids(user)
            if hidden_ids:
                qs = qs.exclude(id__in=hidden_ids)
            pool_items = [
                {
                    "post_id": str(p.id),
                    "reason": "explore",
                    "explanation": None,
                }
                for p in qs.order_by("-id")[:FOR_YOU_SESSION_POOL_SIZE]
            ]
        else:
            candidates_for_rust: list[Any] = []
            if is_feature_enabled("rust_feed_service", user):
                seen_cutoff = timezone.now() - timedelta(days=SEEN_DEDUP_DAYS)
                seen_subq = PostImpression.objects.filter(
                    user=user,
                    created_at__gte=seen_cutoff,
                ).values("post_id")
                hidden_ids = _get_hidden_post_ids(user)
                rust_qs = visible_feed_posts_for(user).exclude(id__in=seen_subq)
                if hidden_ids:
                    rust_qs = rust_qs.exclude(id__in=hidden_ids)
                candidates_for_rust = list(rust_qs.order_by("-id")[: FOR_YOU_SESSION_POOL_SIZE * 4])

            rust_items = fetch_for_you_from_rust(
                user=user,
                candidates=candidates_for_rust,
                limit=FOR_YOU_SESSION_POOL_SIZE,
            )

            if rust_items is not None:
                deduped_rust: list[dict[str, Any]] = []
                seen_rust_ids: set[uuid.UUID] = set()
                for item in rust_items:
                    try:
                        pid_uuid = uuid.UUID(str(item["post_id"]))
                    except (KeyError, ValueError, TypeError, AttributeError):
                        continue
                    if pid_uuid in seen_rust_ids:
                        continue
                    seen_rust_ids.add(pid_uuid)
                    deduped_rust.append(
                        {
                            "post_id": str(pid_uuid),
                            "reason": item["reason"],
                            "explanation": item.get("explanation"),
                            "_uuid": pid_uuid,
                        }
                    )
                    if len(deduped_rust) >= FOR_YOU_SESSION_POOL_SIZE:
                        break

                if deduped_rust:
                    candidate_uuids = [it["_uuid"] for it in deduped_rust]
                    visible_ids = set(
                        visible_feed_posts_for(user)
                        .filter(id__in=candidate_uuids)
                        .values_list("id", flat=True)
                    )
                    hidden_ids = _get_hidden_post_ids(user, candidate_uuids)
                    pool_items = [
                        {
                            "post_id": it["post_id"],
                            "reason": it["reason"],
                            "explanation": it["explanation"],
                        }
                        for it in deduped_rust
                        if it["_uuid"] in visible_ids and it["_uuid"] not in hidden_ids
                    ]
                else:
                    pool_items = []
            else:
                ranking_result = rank_for_you_detailed(
                    user=user,
                    limit=clamped_limit,
                    pool_limit=FOR_YOU_SESSION_POOL_SIZE,
                    use_snapshot_cache=True,
                )
                pool_items = [
                    {
                        "post_id": str(item.post_id),
                        "reason": item.reason,
                        "explanation": item.explanation,
                    }
                    for item in ranking_result.items
                ]

        session_data = {
            "version": current_ver,
            "is_control": is_control,
            "items": pool_items,
        }
        cache.set(
            f"feed:foryou:sess:{user.id}:{sid}",
            session_data,
            FOR_YOU_SESSION_TTL_SECONDS,
        )
        if is_control:
            cache.set(
                _user_feed_control_key(user.id),
                {
                    "version": current_ver,
                    "post_ids": [item["post_id"] for item in pool_items],
                },
                FOR_YOU_SESSION_TTL_SECONDS,
            )
        else:
            cache.delete(_user_feed_control_key(user.id))

    pool_items = session_data["items"]
    if offset >= len(pool_items):
        return {"items": [], "next_cursor": None}

    tail = pool_items[offset:]
    tail_uuids: list[uuid.UUID] = []
    for it in tail:
        try:
            tail_uuids.append(uuid.UUID(str(it["post_id"])))
        except (KeyError, ValueError, TypeError, AttributeError):
            continue

    if not tail_uuids:
        return {"items": [], "next_cursor": None}

    visible_ids = set(
        visible_feed_posts_for(user).filter(id__in=tail_uuids).values_list("id", flat=True)
    )
    hidden_ids = _get_hidden_post_ids(user, tail_uuids)

    collected: list[tuple[int, dict[str, Any]]] = []
    seen_page_ids: set[uuid.UUID] = set()
    has_more = False

    for rel_idx, item in enumerate(tail):
        try:
            uid = uuid.UUID(str(item["post_id"]))
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        if uid not in visible_ids or uid in hidden_ids or uid in seen_page_ids:
            continue
        if len(collected) < clamped_limit:
            seen_page_ids.add(uid)
            collected.append((offset + rel_idx + 1, item))
        else:
            has_more = True
            break

    page_items: list[dict[str, Any]] = []
    for idx, (abs_next_idx, item) in enumerate(collected):
        is_last_overall = (idx == len(collected) - 1) and not has_more
        entry: dict[str, Any] = {
            "post_id": str(item["post_id"]),
            "reason": item["reason"],
            "cursor": None if is_last_overall else f"{sid}:{abs_next_idx}",
        }
        explanation = item.get("explanation")
        if explanation is not None:
            entry["explanation"] = str(explanation)[:MAX_EXPLANATION_LENGTH]
        page_items.append(entry)

    next_cursor = f"{sid}:{collected[-1][0]}" if has_more and collected else None
    return {"items": page_items, "next_cursor": next_cursor}


def normalize_hashtag(raw: str) -> str:
    """Normaliza hashtag (NFC, sem # inicial, trim, lowercase)."""
    if not isinstance(raw, str):
        return ""
    text = unicodedata.normalize("NFC", raw).strip()
    while text.startswith("#"):
        text = text[1:].strip()
    return text.lower()


def _get_visible_post_or_raise(user, raw_post_id) -> Post:
    try:
        parsed_id = (
            raw_post_id
            if isinstance(raw_post_id, uuid.UUID)
            else uuid.UUID(str(raw_post_id).strip())
        )
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Publicação não encontrada.")

    post = visible_feed_posts_for(user).filter(pk=parsed_id).first()
    if post is None:
        raise ValueError("Publicação não encontrada.")
    return post


def record_feed_feedback(
    *,
    user,
    feedback_type: str,
    post_id=None,
    value: str = "",
) -> tuple[FeedFeedback, bool]:
    """
    Registra feedback explícito do usuário de forma idempotente com validação de
    visibilidade anti-enumeração, troca atômica de sinal oposto (more_hashtag <-> less_hashtag)
    e invalidação do cache de sessão do feed.
    """
    if feedback_type not in set(FeedFeedback.FeedbackType.values):
        raise ValueError("Tipo de feedback inválido.")

    post: Optional[Post] = None
    if feedback_type in (
        FeedFeedback.FeedbackType.HIDE_POST,
        FeedFeedback.FeedbackType.LESS_SIMILAR,
    ):
        target_id = post_id
        if target_id is None and isinstance(value, str) and value.strip():
            target_id = value.strip()
        if target_id is None:
            msg = (
                "Publicação é obrigatória para ocultar."
                if feedback_type == FeedFeedback.FeedbackType.HIDE_POST
                else "Publicação é obrigatória para este feedback."
            )
            raise ValueError(msg)
        post = _get_visible_post_or_raise(user, target_id)
        norm_val = str(post.id)
        fb, created = FeedFeedback.objects.get_or_create(
            user=user,
            feedback_type=feedback_type,
            value=norm_val,
            defaults={"post": post},
        )
    elif feedback_type == FeedFeedback.FeedbackType.LESS_AUTHOR:
        if post_id is not None:
            post = _get_visible_post_or_raise(user, post_id)
            target_author = post.author
            if isinstance(value, str) and value.strip():
                try:
                    val_uuid = uuid.UUID(value.strip())
                except (ValueError, TypeError, AttributeError):
                    raise ValueError("Autor inválido.")
                if val_uuid != target_author.id:
                    raise ValueError("Autor divergente da publicação informada.")
        else:
            raw_val = value.strip() if isinstance(value, str) else ""
            if not raw_val:
                raise ValueError("Autor ou publicação é obrigatório.")
            try:
                author_uuid = uuid.UUID(raw_val)
            except (ValueError, TypeError, AttributeError):
                raise ValueError("Autor não encontrado.")
            User = get_user_model()
            target_author = User.objects.filter(
                pk=author_uuid,
                is_active=True,
                status=User.Status.ACTIVE,
            ).first()
            if target_author is None or is_user_blocked(user, target_author):
                raise ValueError("Autor não encontrado.")

        norm_val = str(target_author.id)
        fb, created = FeedFeedback.objects.get_or_create(
            user=user,
            feedback_type=FeedFeedback.FeedbackType.LESS_AUTHOR,
            value=norm_val,
            defaults={"post": post},
        )
    else:
        # MORE_HASHTAG / LESS_HASHTAG
        if post_id is not None:
            post = _get_visible_post_or_raise(user, post_id)

        norm_val = normalize_hashtag(value)
        if not norm_val or any(c.isspace() for c in norm_val) or len(norm_val) > 200:
            raise ValueError("Hashtag inválida.")

        opposite_type = (
            FeedFeedback.FeedbackType.LESS_HASHTAG
            if feedback_type == FeedFeedback.FeedbackType.MORE_HASHTAG
            else FeedFeedback.FeedbackType.MORE_HASHTAG
        )
        with transaction.atomic():
            FeedFeedback.objects.filter(
                user=user,
                feedback_type=opposite_type,
                value=norm_val,
            ).delete()
            fb, created = FeedFeedback.objects.get_or_create(
                user=user,
                feedback_type=feedback_type,
                value=norm_val,
                defaults={"post": post},
            )

    invalidate_user_feed_cache(user.id)
    return fb, created


def _build_post_excerpt(content_text: str, max_len: int = 80) -> Optional[str]:
    compact = " ".join((content_text or "").split())
    if not compact:
        return None
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 3].rstrip() + "..."


def enrich_feed_feedbacks_for_read(*, user, feedbacks: list[FeedFeedback]) -> list[FeedFeedback]:
    """
    Anexa `_author_username` e `_post_excerpt` em lote respeitando visibilidade atual
    via `visible_posts_for(user)` e bloqueios bidirecionais sem N+1.
    """
    if not feedbacks:
        return feedbacks

    post_ids = [fb.post_id for fb in feedbacks if fb.post_id is not None]
    visible_post_ids: set[uuid.UUID] = set()
    if post_ids:
        visible_post_ids = set(
            visible_posts_for(user).filter(id__in=post_ids).values_list("id", flat=True)
        )

    less_author_ids: set[uuid.UUID] = set()
    for fb in feedbacks:
        if fb.feedback_type == FeedFeedback.FeedbackType.LESS_AUTHOR:
            raw_id = fb.value or (str(fb.post.author_id) if fb.post_id and fb.post else "")
            if raw_id:
                try:
                    less_author_ids.add(uuid.UUID(str(raw_id).strip()))
                except (ValueError, TypeError, AttributeError):
                    continue

    visible_authors_map: dict[uuid.UUID, str] = {}
    if less_author_ids:
        blocked_ids: set[uuid.UUID] = set()
        for blocker_id, blocked_id in Block.objects.filter(
            Q(blocker=user, blocked_id__in=less_author_ids)
            | Q(blocker_id__in=less_author_ids, blocked=user)
        ).values_list("blocker_id", "blocked_id"):
            blocked_ids.add(blocker_id if blocker_id != user.id else blocked_id)

        allowed_author_ids = less_author_ids - blocked_ids
        if allowed_author_ids:
            User = get_user_model()
            visible_authors_map = dict(
                User.objects.filter(
                    pk__in=allowed_author_ids,
                    is_active=True,
                    status=User.Status.ACTIVE,
                ).values_list("id", "username")
            )

    for fb in feedbacks:
        author_username: Optional[str] = None
        post_excerpt: Optional[str] = None

        if fb.feedback_type in (
            FeedFeedback.FeedbackType.HIDE_POST,
            FeedFeedback.FeedbackType.LESS_SIMILAR,
        ):
            if fb.post_id in visible_post_ids and fb.post is not None:
                author_username = fb.post.author.username
                post_excerpt = _build_post_excerpt(fb.post.content_text)
        elif fb.feedback_type == FeedFeedback.FeedbackType.LESS_AUTHOR:
            raw_id = fb.value or (str(fb.post.author_id) if fb.post_id and fb.post else "")
            try:
                author_uuid = uuid.UUID(str(raw_id).strip())
            except (ValueError, TypeError, AttributeError):
                author_uuid = None
            if author_uuid is not None:
                author_username = visible_authors_map.get(author_uuid)
            if fb.post_id in visible_post_ids and fb.post is not None:
                post_excerpt = _build_post_excerpt(fb.post.content_text)

        fb._author_username = author_username
        fb._post_excerpt = post_excerpt

    return feedbacks


def list_user_feed_feedbacks(*, user) -> list[FeedFeedback]:
    """Lista os feedbacks explícitos pertencentes apenas a `user` com resumo seguro."""
    feedbacks = list(
        FeedFeedback.objects.filter(user=user)
        .select_related("post", "post__author")
        .order_by("-created_at", "-id")
    )
    return enrich_feed_feedbacks_for_read(user=user, feedbacks=feedbacks)


def delete_feed_feedback(*, user, feedback_id) -> bool:
    """
    Remove feedback pertencente a `user` (reversibilidade §8 / anti-IDOR).
    Invalida o cache de sessão quando removido.
    """
    deleted, _ = FeedFeedback.objects.filter(pk=feedback_id, user=user).delete()
    if deleted > 0:
        invalidate_user_feed_cache(user.id)
        return True
    return False


def is_post_author_in_network(*, user, post: Optional[Post]) -> bool:
    """Retorna True se `user` segue ativamente o autor de `post`."""
    if user is None or getattr(user, "is_anonymous", True) or post is None:
        return False
    if post.author_id == user.id:
        return False
    return Follow.objects.filter(
        follower=user,
        followed_id=post.author_id,
        status=Follow.Status.ACTIVE,
    ).exists()


def clear_user_feed_history(*, user) -> None:
    """
    Remove exclusivamente `PostImpression` e `FeedFeedback` pertencentes a `user`
    em transação atômica (LGPD) e invalida o cache de sessão do feed.
    """
    if user is None or getattr(user, "is_anonymous", True):
        return
    with transaction.atomic():
        PostImpression.objects.filter(user=user).delete()
        FeedFeedback.objects.filter(user=user).delete()
    invalidate_user_feed_cache(user.id)


def purge_old_feed_impressions(retention_days: int = 90) -> int:
    """Remove registros de `PostImpression` anteriores à janela de retenção."""
    cutoff = timezone.now() - timedelta(days=retention_days)
    deleted, _ = PostImpression.objects.filter(created_at__lt=cutoff).delete()
    return deleted


def record_feed_impressions(*, user, items: list[dict[str, Any]]) -> int:
    """
    Registra impressões em lote apenas para posts visíveis para `user` via
    `visible_feed_posts_for(user)`. Respeita opt-out LGPD §9 retornando 0 sem gravar.
    """
    enabled = (
        UserProfile.objects.filter(user=user)
        .values_list("algorithmic_feed_enabled", flat=True)
        .first()
    )
    if enabled is False:
        return 0
    if not items:
        return 0
    if len(items) > MAX_IMPRESSIONS_BATCH:
        raise ValueError(f"Máximo de {MAX_IMPRESSIONS_BATCH} impressões por lote.")

    parsed_items: list[tuple[uuid.UUID, dict[str, Any]]] = []
    candidate_ids: list[uuid.UUID] = []
    seen_candidates: set[uuid.UUID] = set()
    for item in items:
        try:
            raw_pid = item["post_id"]
            pid = raw_pid if isinstance(raw_pid, uuid.UUID) else uuid.UUID(str(raw_pid))
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        if pid in seen_candidates:
            continue
        seen_candidates.add(pid)
        candidate_ids.append(pid)
        parsed_items.append((pid, item))

    if not candidate_ids:
        return 0

    visible_ids = set(
        visible_feed_posts_for(user).filter(id__in=candidate_ids).values_list("id", flat=True)
    )

    ctrl_cache = cache.get(_user_feed_control_key(user.id))
    ctrl_post_ids: set[str] = set()
    if isinstance(ctrl_cache, dict) and ctrl_cache.get("version") == _get_user_feed_version(
        user.id
    ):
        ctrl_post_ids = {str(p) for p in (ctrl_cache.get("post_ids") or ())}

    valid_sources = set(PostImpression.Source.values)
    objs: list[PostImpression] = []
    for pid, item in parsed_items:
        if pid not in visible_ids:
            continue
        source = item.get("source") or PostImpression.Source.FOR_YOU
        if source not in valid_sources:
            source = PostImpression.Source.FOR_YOU
        reason = str(item.get("reason") or "")[:32]
        try:
            position = max(0, min(int(item.get("position", 0)), 32767))
        except (ValueError, TypeError):
            position = 0
        qualified = bool(item.get("qualified", True))
        # A marcação de grupo de controle é definida exclusivamente no servidor.
        is_control = source == PostImpression.Source.FOR_YOU and str(pid) in ctrl_post_ids
        objs.append(
            PostImpression(
                user=user,
                post_id=pid,
                source=source,
                reason=reason,
                position=position,
                qualified=qualified,
                is_control=is_control,
                weights_version=FEED_WEIGHTS_VERSION,
            )
        )

    if not objs:
        return 0

    PostImpression.objects.bulk_create(objs)
    return len(objs)


def get_feed_transparency_payload() -> dict[str, Any]:
    """
    Retorna pesos, janelas e parâmetros públicos do motor ético (Rev 3 §10),
    sem expor limiares internos anti-abuso ou dados pessoais de usuários.
    """
    payload: dict[str, Any] = dict(get_public_feed_parameters())
    payload.update(
        {
            "reference_window_days": REFERENCE_WINDOW_DAYS,
            "candidate_window_days": CANDIDATE_WINDOW_DAYS,
            "seen_dedup_days": SEEN_DEDUP_DAYS,
            "less_author_halflife_days": LESS_AUTHOR_HALFLIFE_DAYS,
            "less_author_max_age_days": LESS_AUTHOR_MAX_AGE_DAYS,
            "less_author_min_factor": LESS_AUTHOR_MIN_FACTOR,
            "control_slice_ratio": CONTROL_SLICE_RATIO,
            "negative_signals_normalization": {
                "method": "bayesian_smoothed_baseline_ramp",
                "description": (
                    "Hide (H_norm) and report (R_norm) rates are Bayesian-smoothed with "
                    "smoothing_alpha against the 7-day public reference mean (mu). "
                    "Rates at or below mu receive 0.0 penalty; rates above mu scale linearly "
                    "to 1.0 up to an internal operational cap kept private to prevent gaming."
                ),
            },
        }
    )
    return payload
