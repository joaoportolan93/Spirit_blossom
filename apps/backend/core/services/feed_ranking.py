"""
Motor ético puro do feed "Para Você" — Rev 3 (Caminho A).

Pipeline em 4 estágios internos sem HTTP/endpoints:
1. Sourcing de candidatos (in-network, out-of-network público e cota <=10% autores novos)
2. Filtros duros (visibilidade/privacidade/Block/Mute, já visto 14d, hide_post)
3. Ranker ético (A, S, C, K_sat, H_norm, R_norm, frescor, less_author D2, desempate)
4. Diversidade e entrega skeleton (teto 2/autor, gamma^(n-1), mix ~50/50, FeedReason)
"""

from __future__ import annotations

import array
import math
import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Optional, Sequence

from django.db.models import Q
from django.utils import timezone

from core.models import (
    FeedFeedback,
    Follow,
    Post,
    PostBookmark,
    PostEmbedding,
    PostImpression,
    PostLike,
    UserProfile,
)
from core.services.feed_constants import (
    AUTHOR_PAGE_CAP,
    AUTHOR_REPEAT_GAMMA,
    CANDIDATE_WINDOW_DAYS,
    COLD_START_ENGAGEMENT_THRESHOLD,
    FOR_YOU_SESSION_POOL_SIZE,
    IN_NETWORK_SHARE,
    LESS_AUTHOR_HALFLIFE_DAYS,
    LESS_AUTHOR_MAX_AGE_DAYS,
    LESS_AUTHOR_MIN_FACTOR,
    LESS_HASHTAG_OUT_FACTOR,
    LESS_SIMILAR_MAX_AGE_DAYS,
    LESS_SIMILAR_MAX_SIGNALS,
    LESS_SIMILAR_MIN_SHARED_TOKENS,
    LESS_SIMILAR_OUT_FACTOR,
    LESS_SIMILAR_TOKEN_JACCARD_MIN,
    MAX_HASHTAG_EXPLANATION_LENGTH,
    NEW_AUTHOR_EXPLORATION_SHARE,
    NEW_AUTHOR_MAX_ACCOUNT_AGE_DAYS,
    NEW_AUTHOR_MAX_POSTS,
    SEEN_DEDUP_DAYS,
    USER_AFFINITY_WINDOW_DAYS,
    WEIGHT_AFFINITY,
    WEIGHT_HEALTHY_CONVO,
    WEIGHT_HIDE,
    WEIGHT_LIKE,
    WEIGHT_REPORT,
    WEIGHT_SAVE,
    get_freshness_halflife_hours,
    get_internal_abuse_thresholds,
    get_less_similar_embed_threshold,
)
from core.services.feed_stats import (
    PostSignalCounts,
    ReferenceSnapshot,
    build_reference_snapshot,
    compute_empirical_percentile,
    compute_healthy_convo_saturation,
    compute_smoothed_rate,
    normalize_absolute_penalty,
)
from core.utils.visibility import count_public_posts_by_authors, visible_feed_posts_for


@dataclass(frozen=True)
class SkeletonItem:
    """Item do contrato skeleton (Bluesky Pattern)."""

    post_id: uuid.UUID
    reason: str
    explanation: Optional[str] = None
    score: float = 0.0
    in_network: bool = False
    is_new_author: bool = False


@dataclass(frozen=True)
class ScoreBreakdown:
    """Decomposição auditável do score de um candidato."""

    post_id: uuid.UUID
    author_id: uuid.UUID
    in_network: bool
    is_new_author: bool
    affinity: float
    save_percentile: float
    like_percentile: float
    healthy_convo_percentile: float
    hide_norm: float
    report_norm: float
    raw_score: float
    freshness_factor: float
    less_author_factor: float
    base_score: float
    matched_hashtag: Optional[str] = None
    has_disliked_hashtag: bool = False
    has_less_similar: bool = False


@dataclass(frozen=True)
class LessSimilarSignal:
    """Sinal `less_similar` pré-carregado com embedding e tokens significativos."""

    post_id: uuid.UUID
    tokens: frozenset[str]
    model_name: Optional[str] = None
    vector: Optional[tuple[float, ...]] = None


@dataclass(frozen=True)
class RankingResult:
    """Resultado completo do motor para inspeção, auditoria e simulação."""

    items: list[SkeletonItem]
    breakdowns: dict[uuid.UUID, ScoreBreakdown] = field(default_factory=dict)
    is_opted_out: bool = False
    is_cold_start: bool = False


@dataclass(frozen=True)
class UserFeedContext:
    """Contexto de afinidade e sinais individuais do espectador."""

    user_id: uuid.UUID
    algorithmic_feed_enabled: bool
    is_cold_start: bool
    followed_ids: frozenset[uuid.UUID]
    author_engagement_scores: dict[uuid.UUID, float]
    preferred_hashtags: frozenset[str]
    engaged_hashtags: dict[str, float]
    liked_feedback_hashtags: frozenset[str]
    disliked_hashtags: frozenset[str]
    less_author_factors: dict[uuid.UUID, float]
    hidden_post_ids: frozenset[uuid.UUID]
    seen_post_ids: frozenset[uuid.UUID]
    saved_by_following_post_ids: frozenset[uuid.UUID]
    user_embedding: Optional[tuple[float, ...]]
    less_similar_signals: tuple[LessSimilarSignal, ...] = ()


_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_LESS_SIMILAR_STOPWORDS = frozenset(
    {
        "que",
        "com",
        "para",
        "por",
        "uma",
        "uns",
        "umas",
        "dos",
        "das",
        "nos",
        "nas",
        "pelo",
        "pela",
        "pelos",
        "pelas",
        "como",
        "mais",
        "menos",
        "muito",
        "muita",
        "muitos",
        "muitas",
        "isso",
        "isto",
        "aquilo",
        "esse",
        "essa",
        "este",
        "esta",
        "eles",
        "elas",
        "voce",
        "você",
        "voces",
        "vocês",
        "meu",
        "minha",
        "seu",
        "sua",
        "sobre",
        "entre",
        "depois",
        "antes",
        "ainda",
        "aqui",
        "ali",
        "onde",
        "quando",
        "quem",
        "qual",
        "quais",
        "porque",
        "porquê",
        "entao",
        "então",
        "mas",
        "porem",
        "porém",
        "tambem",
        "também",
        "nao",
        "não",
        "sim",
        "foi",
        "era",
        "sao",
        "são",
        "ser",
        "ter",
        "tem",
        "tinha",
        "está",
        "estao",
        "estão",
        "vai",
        "vou",
        "hoje",
        "ontem",
        "amanha",
        "amanhã",
        "the",
        "and",
        "for",
        "that",
        "this",
        "with",
        "from",
        "are",
        "was",
        "were",
        "have",
        "has",
        "had",
        "not",
        "but",
        "you",
        "your",
        "they",
        "their",
        "about",
        "just",
        "like",
        "what",
        "when",
        "where",
        "which",
        "who",
        "how",
    }
)


def _extract_meaningful_tokens(text: str, tags: Sequence[str] = ()) -> frozenset[str]:
    normalized = unicodedata.normalize("NFC", text or "").lower()
    tokens = {
        tok
        for tok in _TOKEN_RE.findall(normalized)
        if len(tok) >= 3 and any(ch.isalpha() for ch in tok) and tok not in _LESS_SIMILAR_STOPWORDS
    }
    for tag in tags:
        clean = _normalize_tag(tag)
        if (
            len(clean) >= 3
            and any(ch.isalpha() for ch in clean)
            and clean not in _LESS_SIMILAR_STOPWORDS
        ):
            tokens.add(clean)
    return frozenset(tokens)


def _matches_less_similar(
    *,
    cand_tokens: frozenset[str],
    cand_model_name: Optional[str],
    cand_vector: Optional[tuple[float, ...]],
    signals: Sequence[LessSimilarSignal],
    embed_threshold: float,
) -> bool:
    for sig in signals:
        if (
            cand_vector is not None
            and sig.vector is not None
            and cand_model_name
            and cand_model_name == sig.model_name
            and len(cand_vector) == len(sig.vector)
        ):
            if _cosine_similarity(cand_vector, sig.vector) >= embed_threshold:
                return True
            continue
        if cand_tokens and sig.tokens:
            shared = len(cand_tokens & sig.tokens)
            if shared >= LESS_SIMILAR_MIN_SHARED_TOKENS:
                union = len(cand_tokens | sig.tokens)
                if union > 0 and (shared / union) >= LESS_SIMILAR_TOKEN_JACCARD_MIN:
                    return True
    return False


def _normalize_tag(raw: str) -> str:
    return raw.lstrip("#").strip().lower()


def _decode_unit_vector(vector_bytes: bytes | memoryview) -> Optional[tuple[float, ...]]:
    if not vector_bytes:
        return None
    raw_bytes = bytes(vector_bytes)
    if len(raw_bytes) % 4 != 0 or len(raw_bytes) == 0:
        return None
    arr = array.array("f")
    arr.frombytes(raw_bytes)
    norm = math.sqrt(sum(v * v for v in arr))
    if norm <= 0.0:
        return None
    return tuple(v / norm for v in arr)


def _cosine_similarity(vec_a: tuple[float, ...], vec_b: tuple[float, ...]) -> float:
    if len(vec_a) != len(vec_b) or not vec_a:
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    return max(0.0, min(1.0, dot))


def _compute_less_author_factor(age_days: float) -> float:
    if age_days >= LESS_AUTHOR_MAX_AGE_DAYS:
        return 1.0
    strength = 0.5 ** (max(0.0, age_days) / LESS_AUTHOR_HALFLIFE_DAYS)
    return 1.0 - (1.0 - LESS_AUTHOR_MIN_FACTOR) * strength


def build_user_feed_context(
    *,
    user,
    now: Optional[datetime] = None,
) -> UserFeedContext:
    """
    Constrói o contexto de preferências e histórico recente do espectador.
    Respeita D1: se `algorithmic_feed_enabled=False`, retorna contexto vazio sem perfilar.
    """
    ref_now = now or timezone.now()
    if user is None or getattr(user, "is_anonymous", True):
        return UserFeedContext(
            user_id=uuid.UUID(int=0),
            algorithmic_feed_enabled=False,
            is_cold_start=True,
            followed_ids=frozenset(),
            author_engagement_scores={},
            preferred_hashtags=frozenset(),
            engaged_hashtags={},
            liked_feedback_hashtags=frozenset(),
            disliked_hashtags=frozenset(),
            less_author_factors={},
            hidden_post_ids=frozenset(),
            seen_post_ids=frozenset(),
            saved_by_following_post_ids=frozenset(),
            user_embedding=None,
        )

    profile_row = (
        UserProfile.objects.filter(user=user)
        .values("algorithmic_feed_enabled", "preferred_hashtags")
        .first()
    )
    enabled = bool(profile_row["algorithmic_feed_enabled"]) if profile_row else True
    if not enabled:
        return UserFeedContext(
            user_id=user.id,
            algorithmic_feed_enabled=False,
            is_cold_start=True,
            followed_ids=frozenset(),
            author_engagement_scores={},
            preferred_hashtags=frozenset(),
            engaged_hashtags={},
            liked_feedback_hashtags=frozenset(),
            disliked_hashtags=frozenset(),
            less_author_factors={},
            hidden_post_ids=frozenset(),
            seen_post_ids=frozenset(),
            saved_by_following_post_ids=frozenset(),
            user_embedding=None,
        )

    raw_pref_tags = (profile_row or {}).get("preferred_hashtags") or []
    preferred_hashtags = frozenset(
        norm for t in raw_pref_tags if isinstance(t, str) and (norm := _normalize_tag(t))
    )

    followed_ids = frozenset(
        Follow.objects.filter(follower=user, status=Follow.Status.ACTIVE).values_list(
            "followed_id", flat=True
        )
    )

    affinity_cutoff = ref_now - timedelta(days=USER_AFFINITY_WINDOW_DAYS)
    bookmarks = list(
        PostBookmark.objects.filter(user=user, created_at__gte=affinity_cutoff).values(
            "post_id", "post__author_id"
        )
    )
    likes = list(
        PostLike.objects.filter(user=user, created_at__gte=affinity_cutoff).values(
            "post_id", "post__author_id"
        )
    )

    total_engagements = len(bookmarks) + len(likes)
    is_cold_start = total_engagements < COLD_START_ENGAGEMENT_THRESHOLD

    author_scores: dict[uuid.UUID, float] = {}
    engaged_post_weights: dict[uuid.UUID, float] = {}
    for row in bookmarks:
        aid = row["post__author_id"]
        pid = row["post_id"]
        author_scores[aid] = author_scores.get(aid, 0.0) + 3.0
        engaged_post_weights[pid] = engaged_post_weights.get(pid, 0.0) + 3.0
    for row in likes:
        aid = row["post__author_id"]
        pid = row["post_id"]
        author_scores[aid] = author_scores.get(aid, 0.0) + 1.0
        engaged_post_weights[pid] = engaged_post_weights.get(pid, 0.0) + 1.0

    engaged_hashtags: dict[str, float] = {}
    if engaged_post_weights:
        tag_rows = Post.hashtags.through.objects.filter(
            post_id__in=list(engaged_post_weights.keys())
        ).values("post_id", "hashtag__name")
        for row in tag_rows:
            tname = _normalize_tag(row["hashtag__name"])
            weight = engaged_post_weights.get(row["post_id"], 0.0)
            engaged_hashtags[tname] = engaged_hashtags.get(tname, 0.0) + weight

    # Embedding médio do usuário (opcional / gracioso se ausente)
    user_embedding: Optional[tuple[float, ...]] = None
    if engaged_post_weights:
        accum: list[float] = []
        for emb in PostEmbedding.objects.filter(post_id__in=list(engaged_post_weights.keys())):
            vec = _decode_unit_vector(emb.vector_bytes)
            if vec is None:
                continue
            w = engaged_post_weights.get(emb.post_id, 1.0)
            if not accum:
                accum = [v * w for v in vec]
            elif len(accum) == len(vec):
                for idx, val in enumerate(vec):
                    accum[idx] += val * w
        if accum:
            norm = math.sqrt(sum(v * v for v in accum))
            if norm > 0.0:
                user_embedding = tuple(v / norm for v in accum)

    # Feedbacks explícitos (resolve conflito more_hashtag vs less_hashtag pelo mais recente)
    hidden_post_ids: set[uuid.UUID] = set()
    less_author_factors: dict[uuid.UUID, float] = {}
    latest_hashtag_fb: dict[str, tuple[datetime, uuid.UUID, str]] = {}
    less_similar_candidates: list[tuple[datetime, uuid.UUID, Post]] = []

    feedback_qs = (
        FeedFeedback.objects.filter(user=user)
        .select_related("post")
        .prefetch_related("post__hashtags")
        .order_by("created_at", "id")
    )
    for fb in feedback_qs:
        if fb.feedback_type == FeedFeedback.FeedbackType.HIDE_POST:
            if fb.post_id:
                hidden_post_ids.add(fb.post_id)
            else:
                try:
                    hidden_post_ids.add(uuid.UUID(fb.value))
                except ValueError:
                    pass
        elif fb.feedback_type == FeedFeedback.FeedbackType.LESS_SIMILAR:
            if fb.post_id:
                hidden_post_ids.add(fb.post_id)
                age_days = (ref_now - fb.created_at).total_seconds() / 86400.0
                if age_days <= LESS_SIMILAR_MAX_AGE_DAYS and fb.post is not None:
                    less_similar_candidates.append((fb.created_at, fb.id, fb.post))
            else:
                try:
                    hidden_post_ids.add(uuid.UUID(fb.value))
                except ValueError:
                    pass
        elif fb.feedback_type == FeedFeedback.FeedbackType.LESS_AUTHOR:
            try:
                target_author_id = uuid.UUID(fb.value)
            except ValueError:
                continue
            age_days = (ref_now - fb.created_at).total_seconds() / 86400.0
            factor = _compute_less_author_factor(age_days)
            if factor < 1.0:
                less_author_factors[target_author_id] = min(
                    less_author_factors.get(target_author_id, 1.0),
                    factor,
                )
        elif fb.feedback_type in (
            FeedFeedback.FeedbackType.MORE_HASHTAG,
            FeedFeedback.FeedbackType.LESS_HASHTAG,
        ):
            tag = _normalize_tag(fb.value)
            if not tag:
                continue
            current = latest_hashtag_fb.get(tag)
            candidate = (fb.created_at, fb.id, fb.feedback_type)
            if current is None or (candidate[0], candidate[1]) >= (current[0], current[1]):
                latest_hashtag_fb[tag] = candidate

    liked_feedback_hashtags = frozenset(
        tag
        for tag, (_, _, ftype) in latest_hashtag_fb.items()
        if ftype == FeedFeedback.FeedbackType.MORE_HASHTAG
    )
    disliked_hashtags = frozenset(
        tag
        for tag, (_, _, ftype) in latest_hashtag_fb.items()
        if ftype == FeedFeedback.FeedbackType.LESS_HASHTAG
    )

    less_similar_signals: list[LessSimilarSignal] = []
    if less_similar_candidates:
        less_similar_candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        recent_less_similar = less_similar_candidates[:LESS_SIMILAR_MAX_SIGNALS]
        origin_ids = [origin_post.id for _, _, origin_post in recent_less_similar]
        origin_embeddings: dict[uuid.UUID, tuple[str, tuple[float, ...]]] = {}
        for emb in PostEmbedding.objects.filter(post_id__in=origin_ids):
            vec = _decode_unit_vector(emb.vector_bytes)
            if vec is not None:
                origin_embeddings[emb.post_id] = (emb.model_name, vec)
        for _, _, origin_post in recent_less_similar:
            origin_tags = [_normalize_tag(h.name) for h in origin_post.hashtags.all()]
            tokens = _extract_meaningful_tokens(origin_post.content_text or "", origin_tags)
            emb_pair = origin_embeddings.get(origin_post.id)
            less_similar_signals.append(
                LessSimilarSignal(
                    post_id=origin_post.id,
                    tokens=tokens,
                    model_name=emb_pair[0] if emb_pair else None,
                    vector=emb_pair[1] if emb_pair else None,
                )
            )

    seen_cutoff = ref_now - timedelta(days=SEEN_DEDUP_DAYS)
    seen_post_ids = frozenset(
        PostImpression.objects.filter(user=user, created_at__gte=seen_cutoff).values_list(
            "post_id", flat=True
        )
    )

    saved_by_following_post_ids: frozenset[uuid.UUID] = frozenset()
    if followed_ids:
        saved_by_following_post_ids = frozenset(
            PostBookmark.objects.filter(
                user_id__in=followed_ids,
                created_at__gte=affinity_cutoff,
            ).values_list("post_id", flat=True)
        )

    return UserFeedContext(
        user_id=user.id,
        algorithmic_feed_enabled=True,
        is_cold_start=is_cold_start,
        followed_ids=followed_ids,
        author_engagement_scores=author_scores,
        preferred_hashtags=preferred_hashtags,
        engaged_hashtags=engaged_hashtags,
        liked_feedback_hashtags=liked_feedback_hashtags,
        disliked_hashtags=disliked_hashtags,
        less_author_factors=less_author_factors,
        hidden_post_ids=frozenset(hidden_post_ids),
        seen_post_ids=seen_post_ids,
        saved_by_following_post_ids=saved_by_following_post_ids,
        user_embedding=user_embedding,
        less_similar_signals=tuple(less_similar_signals),
    )


def _compute_hashtag_affinity(
    *,
    post_tags: Sequence[str],
    ctx: UserFeedContext,
) -> tuple[float, Optional[str]]:
    if not post_tags:
        return 0.0, None

    score = 0.0
    best_positive_tag: Optional[str] = None
    best_positive_weight = 0.0

    for tag in post_tags:
        if tag in ctx.disliked_hashtags:
            # Qualquer hashtag rejeitada neutraliza bônus positivo e explicação por tag no post
            return 0.0, None
        tag_score = 0.0
        if tag in ctx.preferred_hashtags:
            tag_score += 0.45
        if tag in ctx.liked_feedback_hashtags:
            tag_score += 0.50
        if tag in ctx.engaged_hashtags:
            tag_score += min(0.40, 0.15 * math.log1p(ctx.engaged_hashtags[tag]))

        score += tag_score
        if tag_score > best_positive_weight:
            best_positive_weight = tag_score
            best_positive_tag = tag

    clamped = max(0.0, min(1.0, score))
    if clamped <= 0.0:
        return 0.0, None
    return clamped, best_positive_tag


def _compute_affinity(
    *,
    post: Post,
    post_tags: Sequence[str],
    post_vector: Optional[tuple[float, ...]],
    in_network: bool,
    has_less_similar: bool,
    ctx: UserFeedContext,
) -> tuple[float, Optional[str], bool]:
    has_disliked_hashtag = any(tag in ctx.disliked_hashtags for tag in post_tags)
    if not in_network and (has_disliked_hashtag or has_less_similar):
        # Impede que saved_by_following ou embedding reinjurem tópico rejeitado fora da rede
        return 0.0, None, has_disliked_hashtag

    tag_affinity, matched_tag = _compute_hashtag_affinity(post_tags=post_tags, ctx=ctx)

    embed_affinity = 0.0
    if ctx.user_embedding is not None and post_vector is not None:
        embed_affinity = _cosine_similarity(ctx.user_embedding, post_vector)

    if in_network:
        author_hist = ctx.author_engagement_scores.get(post.author_id, 0.0)
        hist_score = min(0.65, 0.20 * math.log1p(author_hist)) if author_hist > 0 else 0.0
        base_in = 0.35 + hist_score
        affinity = min(1.0, max(base_in, tag_affinity, embed_affinity) + 0.25 * tag_affinity)
        return affinity, matched_tag, has_disliked_hashtag

    saved_boost = 0.45 if post.id in ctx.saved_by_following_post_ids else 0.0
    affinity = max(tag_affinity, embed_affinity, saved_boost)
    if tag_affinity > 0 and embed_affinity > 0:
        affinity = min(
            1.0,
            0.6 * max(tag_affinity, embed_affinity) + 0.4 * min(tag_affinity, embed_affinity),
        )
    return min(1.0, affinity), matched_tag, has_disliked_hashtag


def _is_new_author_candidate(
    *,
    post: Post,
    in_network: bool,
    author_post_counts: dict[uuid.UUID, int],
    now: datetime,
    min_age_hours: int,
) -> bool:
    if in_network:
        return False
    if post.visibility != Post.Visibility.PUBLIC:
        return False
    profile = getattr(post.author, "profile", None)
    if profile is not None and profile.is_private:
        return False
    age = now - post.author.date_joined
    if age < timedelta(hours=min_age_hours):
        return False
    if age > timedelta(days=NEW_AUTHOR_MAX_ACCOUNT_AGE_DAYS):
        return False
    return author_post_counts.get(post.author_id, 0) <= NEW_AUTHOR_MAX_POSTS


def _score_candidate(
    *,
    post: Post,
    post_tags: Sequence[str],
    post_vector: Optional[tuple[float, ...]],
    in_network: bool,
    is_new_author: bool,
    has_less_similar: bool,
    ctx: UserFeedContext,
    snapshot: ReferenceSnapshot,
    now: datetime,
    halflife_hours: float,
    hide_limit: float,
    report_limit: float,
) -> ScoreBreakdown:
    counts = snapshot.counts_by_post.get(
        post.id,
        PostSignalCounts(
            post_id=post.id,
            qualified_impressions=0,
            saves=0,
            likes=0,
            healthy_comments=0,
            distinct_hides=0,
            distinct_reports=0,
        ),
    )

    affinity, matched_tag, has_disliked_hashtag = _compute_affinity(
        post=post,
        post_tags=post_tags,
        post_vector=post_vector,
        in_network=in_network,
        has_less_similar=has_less_similar,
        ctx=ctx,
    )

    save_rate = compute_smoothed_rate(
        events=counts.saves,
        impressions=counts.qualified_impressions,
        mu=snapshot.mu_save,
    )
    like_rate = compute_smoothed_rate(
        events=counts.likes,
        impressions=counts.qualified_impressions,
        mu=snapshot.mu_like,
    )
    k_sat = compute_healthy_convo_saturation(counts.healthy_comments)
    hide_rate = compute_smoothed_rate(
        events=counts.distinct_hides,
        impressions=counts.qualified_impressions,
        mu=snapshot.mu_hide,
    )
    report_rate = compute_smoothed_rate(
        events=counts.distinct_reports,
        impressions=counts.qualified_impressions,
        mu=snapshot.mu_report,
    )

    save_pct = compute_empirical_percentile(save_rate, snapshot.sorted_save_rates)
    like_pct = compute_empirical_percentile(like_rate, snapshot.sorted_like_rates)
    healthy_pct = compute_empirical_percentile(k_sat, snapshot.sorted_healthy_convo)

    hide_norm = normalize_absolute_penalty(rate=hide_rate, mu=snapshot.mu_hide, limit=hide_limit)
    report_norm = normalize_absolute_penalty(
        rate=report_rate, mu=snapshot.mu_report, limit=report_limit
    )

    raw_score = max(
        0.0,
        (WEIGHT_AFFINITY * affinity)
        + (WEIGHT_SAVE * save_pct)
        + (WEIGHT_LIKE * like_pct)
        + (WEIGHT_HEALTHY_CONVO * healthy_pct)
        - (WEIGHT_HIDE * hide_norm)
        - (WEIGHT_REPORT * report_norm),
    )

    age_hours = max(0.0, (now - post.created_at).total_seconds() / 3600.0)
    freshness_factor = 0.5 ** (age_hours / halflife_hours)
    less_author_factor = ctx.less_author_factors.get(post.author_id, 1.0)
    disliked_tag_factor = (
        LESS_HASHTAG_OUT_FACTOR if (not in_network and has_disliked_hashtag) else 1.0
    )
    less_similar_factor = LESS_SIMILAR_OUT_FACTOR if (not in_network and has_less_similar) else 1.0
    base_score = (
        raw_score
        * freshness_factor
        * less_author_factor
        * disliked_tag_factor
        * less_similar_factor
    )

    return ScoreBreakdown(
        post_id=post.id,
        author_id=post.author_id,
        in_network=in_network,
        is_new_author=is_new_author,
        affinity=affinity,
        save_percentile=save_pct,
        like_percentile=like_pct,
        healthy_convo_percentile=healthy_pct,
        hide_norm=hide_norm,
        report_norm=report_norm,
        raw_score=raw_score,
        freshness_factor=freshness_factor,
        less_author_factor=less_author_factor,
        base_score=base_score,
        matched_hashtag=matched_tag,
        has_disliked_hashtag=has_disliked_hashtag,
        has_less_similar=has_less_similar,
    )


def _sort_key_for_breakdown(
    bd: ScoreBreakdown,
    *,
    author_count: int,
    hashtag_penalty: float = 1.0,
) -> tuple:
    is_positive = 1 if bd.raw_score > 0.0 else 0
    if is_positive:
        effective = bd.base_score * (AUTHOR_REPEAT_GAMMA**author_count) * hashtag_penalty
    else:
        effective = 0.0
    return (is_positive, effective, bd.freshness_factor, bd.affinity, str(bd.post_id))


def _resolve_reason_and_explanation(
    *,
    bd: ScoreBreakdown,
    ctx: UserFeedContext,
    is_exploration_slot: bool,
) -> tuple[str, Optional[str]]:
    if is_exploration_slot:
        return "new_author", None
    if bd.in_network:
        return "following", None
    if (
        bd.post_id in ctx.saved_by_following_post_ids
        and not bd.has_disliked_hashtag
        and not bd.has_less_similar
    ):
        return "saved_by_following", None
    if bd.matched_hashtag:
        return "hashtag_affinity", bd.matched_hashtag[:MAX_HASHTAG_EXPLANATION_LENGTH]
    return "recommended", None


def _select_next_best(
    *,
    pool: Sequence[ScoreBreakdown],
    selected_ids: set[uuid.UUID],
    author_counts: dict[uuid.UUID, int],
    hashtag_counts: dict[str, int],
    is_cold_start_no_prefs: bool,
) -> Optional[ScoreBreakdown]:
    best: Optional[ScoreBreakdown] = None
    best_key: Optional[tuple] = None
    for bd in pool:
        if bd.post_id in selected_ids:
            continue
        cnt = author_counts.get(bd.author_id, 0)
        if cnt >= AUTHOR_PAGE_CAP:
            continue
        hashtag_penalty = 1.0
        if is_cold_start_no_prefs and bd.matched_hashtag:
            h_cnt = hashtag_counts.get(bd.matched_hashtag, 0)
            if h_cnt > 0:
                hashtag_penalty = 0.5**h_cnt
        key = _sort_key_for_breakdown(bd, author_count=cnt, hashtag_penalty=hashtag_penalty)
        if best_key is None or key > best_key:
            best_key = key
            best = bd
    return best


def rank_for_you_detailed(
    *,
    user,
    limit: int = 20,
    pool_limit: Optional[int] = None,
    now: Optional[datetime] = None,
    comment_counts_provider: Optional[
        Callable[[Sequence[uuid.UUID], datetime], dict[uuid.UUID, int]]
    ] = None,
    use_snapshot_cache: bool = False,
) -> RankingResult:
    """
    Executa o pipeline completo do motor ético "Para Você" (Rev 3 — Caminho A)
    e retorna os itens skeleton junto com a decomposição completa de scores.
    """
    ref_now = now or timezone.now()
    target_limit = min(pool_limit, FOR_YOU_SESSION_POOL_SIZE) if pool_limit is not None else limit
    if target_limit <= 0:
        return RankingResult(items=[], is_opted_out=False)

    ctx = build_user_feed_context(user=user, now=ref_now)
    if not ctx.algorithmic_feed_enabled:
        return RankingResult(items=[], is_opted_out=True, is_cold_start=True)

    # Estágio 1 + 2: Sourcing seguro com visible_feed_posts_for (Block, Mute, Privacidade)
    window_cutoff = ref_now - timedelta(days=CANDIDATE_WINDOW_DAYS)
    base_qs = visible_feed_posts_for(user).filter(created_at__gte=window_cutoff)

    # Out-of-network SOMENTE público e perfil não privado; in-network seguidores + autor
    in_network_q = Q(author=user) | Q(author_id__in=ctx.followed_ids)
    out_network_q = Q(visibility=Post.Visibility.PUBLIC) & ~Q(author__profile__is_private=True)
    candidates_qs = base_qs.filter(in_network_q | out_network_q).prefetch_related("hashtags")

    # Estágio 2: Filtros duros de deduplicação (14d) e hide_post individual
    excluded_ids = ctx.seen_post_ids | ctx.hidden_post_ids
    if excluded_ids:
        candidates_qs = candidates_qs.exclude(id__in=excluded_ids)

    candidates = list(candidates_qs.order_by("-id")[: max(target_limit * 10, 200)])
    if not candidates:
        return RankingResult(items=[], is_opted_out=False, is_cold_start=ctx.is_cold_start)

    candidate_ids = [p.id for p in candidates]
    candidate_author_ids = list({p.author_id for p in candidates})

    author_post_counts = count_public_posts_by_authors(candidate_author_ids)

    embeddings_map: dict[uuid.UUID, tuple[str, tuple[float, ...]]] = {}
    for emb in PostEmbedding.objects.filter(post_id__in=candidate_ids):
        vec = _decode_unit_vector(emb.vector_bytes)
        if vec is not None:
            embeddings_map[emb.post_id] = (emb.model_name, vec)

    snapshot = build_reference_snapshot(
        posts=None,
        extra_posts=candidates,
        now=ref_now,
        comment_counts_provider=comment_counts_provider,
        use_cache=use_snapshot_cache,
    )

    thresholds = get_internal_abuse_thresholds()
    halflife_hours = get_freshness_halflife_hours()
    less_similar_threshold = get_less_similar_embed_threshold()

    breakdowns: dict[uuid.UUID, ScoreBreakdown] = {}
    in_pool: list[ScoreBreakdown] = []
    out_pool: list[ScoreBreakdown] = []
    new_author_pool: list[ScoreBreakdown] = []

    for post in candidates:
        in_network = post.author_id == user.id or post.author_id in ctx.followed_ids
        is_new_author = _is_new_author_candidate(
            post=post,
            in_network=in_network,
            author_post_counts=author_post_counts,
            now=ref_now,
            min_age_hours=thresholds.new_author_min_age_hours,
        )
        post_tags = [_normalize_tag(h.name) for h in post.hashtags.all()]
        emb_pair = embeddings_map.get(post.id)
        has_less_similar = False
        if not in_network and ctx.less_similar_signals:
            cand_tokens = _extract_meaningful_tokens(post.content_text or "", post_tags)
            has_less_similar = _matches_less_similar(
                cand_tokens=cand_tokens,
                cand_model_name=emb_pair[0] if emb_pair else None,
                cand_vector=emb_pair[1] if emb_pair else None,
                signals=ctx.less_similar_signals,
                embed_threshold=less_similar_threshold,
            )
        bd = _score_candidate(
            post=post,
            post_tags=post_tags,
            post_vector=emb_pair[1] if emb_pair else None,
            in_network=in_network,
            is_new_author=is_new_author,
            has_less_similar=has_less_similar,
            ctx=ctx,
            snapshot=snapshot,
            now=ref_now,
            halflife_hours=halflife_hours,
            hide_limit=thresholds.hide_rate_limit,
            report_limit=thresholds.report_rate_limit,
        )
        breakdowns[post.id] = bd
        counts = snapshot.counts_by_post.get(post.id)
        is_extreme_suppressed = (
            bd.hide_norm >= 1.0
            and bd.report_norm >= 1.0
            and counts is not None
            and counts.distinct_hides >= thresholds.min_suppression_signals
            and counts.distinct_reports >= thresholds.min_suppression_signals
        )
        if in_network:
            in_pool.append(bd)
        elif not is_extreme_suppressed:
            out_pool.append(bd)
            if (
                is_new_author
                and not bd.has_disliked_hashtag
                and not bd.has_less_similar
                and bd.less_author_factor >= 1.0
                and (bd.raw_score > 0.0 or (bd.hide_norm == 0.0 and bd.report_norm == 0.0))
            ):
                new_author_pool.append(bd)

    # Estágio 4: Seleção com cota de exploração (<=10%), mix ~50/50, teto 2/autor e gamma^(n-1)
    is_cold_no_prefs = ctx.is_cold_start and not ctx.preferred_hashtags and not ctx.engaged_hashtags
    selected: list[SkeletonItem] = []
    selected_ids: set[uuid.UUID] = set()
    author_counts: dict[uuid.UUID, int] = {}
    hashtag_counts: dict[str, int] = {}

    def _accept(bd: ScoreBreakdown, *, is_exploration: bool) -> None:
        reason, explanation = _resolve_reason_and_explanation(
            bd=bd, ctx=ctx, is_exploration_slot=is_exploration
        )
        cnt = author_counts.get(bd.author_id, 0)
        hashtag_penalty = 1.0
        if is_cold_no_prefs and bd.matched_hashtag:
            h_cnt = hashtag_counts.get(bd.matched_hashtag, 0)
            if h_cnt > 0:
                hashtag_penalty = 0.5**h_cnt
        eff_score = (
            bd.base_score * (AUTHOR_REPEAT_GAMMA**cnt) * hashtag_penalty
            if bd.raw_score > 0.0
            else 0.0
        )
        selected.append(
            SkeletonItem(
                post_id=bd.post_id,
                reason=reason,
                explanation=explanation,
                score=eff_score,
                in_network=bd.in_network,
                is_new_author=bd.is_new_author,
            )
        )
        selected_ids.add(bd.post_id)
        author_counts[bd.author_id] = cnt + 1
        if bd.matched_hashtag:
            hashtag_counts[bd.matched_hashtag] = hashtag_counts.get(bd.matched_hashtag, 0) + 1

    # 4a. Cota de exploração de autores novos (<= 10% da página efetiva)
    effective_limit = min(target_limit, len(candidates))
    max_exploration = math.floor(effective_limit * NEW_AUTHOR_EXPLORATION_SHARE)
    exploration_used = 0
    while exploration_used < max_exploration and len(selected) < target_limit:
        pick = _select_next_best(
            pool=new_author_pool,
            selected_ids=selected_ids,
            author_counts=author_counts,
            hashtag_counts=hashtag_counts,
            is_cold_start_no_prefs=is_cold_no_prefs,
        )
        if pick is None:
            break
        _accept(pick, is_exploration=True)
        exploration_used += 1

    # 4b. Mix ~50/50 in-network / out-of-network nos slots restantes, com backfill gracioso
    remaining_slots = target_limit - len(selected)
    target_in = round(target_limit * IN_NETWORK_SHARE)
    target_out = remaining_slots - min(target_in, remaining_slots)

    in_used = 0
    out_used = 0
    prefer_in_next = True

    while len(selected) < target_limit:
        pick: Optional[ScoreBreakdown] = None
        if prefer_in_next:
            if in_used < target_in:
                pick = _select_next_best(
                    pool=in_pool,
                    selected_ids=selected_ids,
                    author_counts=author_counts,
                    hashtag_counts=hashtag_counts,
                    is_cold_start_no_prefs=is_cold_no_prefs,
                )
                if pick is not None:
                    in_used += 1
            if pick is None and out_used < target_out:
                pick = _select_next_best(
                    pool=out_pool,
                    selected_ids=selected_ids,
                    author_counts=author_counts,
                    hashtag_counts=hashtag_counts,
                    is_cold_start_no_prefs=is_cold_no_prefs,
                )
                if pick is not None:
                    out_used += 1
        else:
            if out_used < target_out:
                pick = _select_next_best(
                    pool=out_pool,
                    selected_ids=selected_ids,
                    author_counts=author_counts,
                    hashtag_counts=hashtag_counts,
                    is_cold_start_no_prefs=is_cold_no_prefs,
                )
                if pick is not None:
                    out_used += 1
            if pick is None and in_used < target_in:
                pick = _select_next_best(
                    pool=in_pool,
                    selected_ids=selected_ids,
                    author_counts=author_counts,
                    hashtag_counts=hashtag_counts,
                    is_cold_start_no_prefs=is_cold_no_prefs,
                )
                if pick is not None:
                    in_used += 1

        # Backfill gracioso se uma das cotas esgotou
        if pick is None:
            pick = _select_next_best(
                pool=in_pool + out_pool,
                selected_ids=selected_ids,
                author_counts=author_counts,
                hashtag_counts=hashtag_counts,
                is_cold_start_no_prefs=is_cold_no_prefs,
            )
            if pick is None:
                break
            if pick.in_network:
                in_used += 1
            else:
                out_used += 1

        _accept(pick, is_exploration=False)
        prefer_in_next = not prefer_in_next

    # Ordena apresentação final respeitando o desempate e decaimento sem perder diversidade
    def _final_sort_key(item: SkeletonItem) -> tuple:
        bd = breakdowns[item.post_id]
        if bd.raw_score == 0.0:
            return _sort_key_for_breakdown(bd, author_count=0)
        return (1, item.score, bd.freshness_factor, bd.affinity, str(bd.post_id))

    selected.sort(key=_final_sort_key, reverse=True)

    return RankingResult(
        items=selected,
        breakdowns=breakdowns,
        is_opted_out=False,
        is_cold_start=ctx.is_cold_start,
    )


def rank_for_you_skeleton(
    *,
    user,
    limit: int = 20,
    now: Optional[datetime] = None,
) -> list[SkeletonItem]:
    """Atalho público que retorna apenas a lista ordenada de SkeletonItem."""
    return rank_for_you_detailed(user=user, limit=limit, now=now).items
