"""
Estatísticas de referência (janela de 7 dias), suavização Bayesiana e
normalização do motor ético "Para Você" (Rev 3 — Caminho A).
"""

from __future__ import annotations

import math
import uuid
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Iterable, Optional, Sequence

from django.core.cache import cache
from django.db.models import Count
from django.utils import timezone

from comments.models import Comment
from core.models import (
    FeedFeedback,
    Post,
    PostBookmark,
    PostImpression,
    PostLike,
    Report,
)
from core.services.feed_constants import (
    HEALTHY_CONVO_CAP,
    HEALTHY_CONVO_MIN_ACCOUNT_AGE_DAYS,
    REFERENCE_WINDOW_DAYS,
    SMOOTHING_ALPHA,
    SNAPSHOT_CACHE_KEY,
    SNAPSHOT_CACHE_TTL_SECONDS,
    get_internal_abuse_thresholds,
)
from core.utils.visibility import public_reference_posts_since

DEFAULT_MU_SAVE = 0.02
DEFAULT_MU_LIKE = 0.05
DEFAULT_MU_HIDE = 0.005
DEFAULT_MU_REPORT = 0.001


@dataclass(frozen=True)
class PostSignalCounts:
    """Contagens agregadas de sinais por publicação."""

    post_id: uuid.UUID
    qualified_impressions: int
    saves: int
    likes: int
    healthy_comments: int
    distinct_hides: int
    distinct_reports: int


@dataclass(frozen=True)
class ReferenceSnapshot:
    """Snapshot de referência de 7 dias com taxas médias e distribuições para percentis."""

    window_days: int
    computed_at: datetime
    mu_save: float
    mu_like: float
    mu_healthy_convo: float
    mu_hide: float
    mu_report: float
    sorted_save_rates: tuple[float, ...]
    sorted_like_rates: tuple[float, ...]
    sorted_healthy_convo: tuple[float, ...]
    counts_by_post: dict[uuid.UUID, PostSignalCounts]


def compute_smoothed_rate(
    *,
    events: int | float,
    impressions: int,
    mu: float,
    alpha: float = SMOOTHING_ALPHA,
) -> float:
    """
    Calcula taxa suavizada Bayesiana: Q = (k + alpha * mu) / (n + alpha).
    Evita distorções de amostra pequena (ex.: 1 visualização + 1 salvamento).
    """
    n = max(0, int(impressions))
    k = max(0.0, float(events))
    return (k + alpha * mu) / (n + alpha)


def compute_healthy_convo_saturation(
    distinct_commenters: int,
    cap: int = HEALTHY_CONVO_CAP,
) -> float:
    """
    Saturação logarítmica para conversa saudável K_sat em [0.0, 1.0].
    Garante que guerras de respostas não superem utilidade duradoura (salvamentos).
    """
    k = max(0, int(distinct_commenters))
    if k == 0 or cap <= 0:
        return 0.0
    return min(1.0, math.log1p(k) / math.log1p(cap))


def normalize_absolute_penalty(*, rate: float, mu: float, limit: float) -> float:
    """
    Normalização por limite absoluto para sinais negativos (Rev 3 §6).
    Taxas em ou abaixo da média de referência recebem 0.0 de penalidade.
    Em populações pequenas onde mu >= limit, mantém o piso em `mu` e usa `limit`
    como largura mínima de rampa para evitar colapso em função degrau.
    """
    if rate <= mu:
        return 0.0
    denom = limit - mu if limit > mu else max(limit, 1e-9)
    return min(1.0, max(0.0, (rate - mu) / denom))


def compute_empirical_percentile(value: float, sorted_population: Sequence[float]) -> float:
    """
    Converte um valor em percentil empírico no intervalo [0.0, 1.0].
    População vazia ou uniformemente zerada retorna 0.0 para evitar inflação artificial.
    """
    n = len(sorted_population)
    if n == 0:
        return 0.0
    lo = bisect_left(sorted_population, value)
    hi = bisect_right(sorted_population, value)
    if lo == 0 and hi == n:
        return 0.0 if value <= 0.0 else 0.5
    return (lo + hi) / (2.0 * n)


def get_healthy_commenter_counts(
    post_ids: Sequence[uuid.UUID],
    *,
    now: Optional[datetime] = None,
    min_account_age_days: int = HEALTHY_CONVO_MIN_ACCOUNT_AGE_DAYS,
) -> dict[uuid.UUID, int]:
    """
    Conta autores distintos e ativos que comentaram no post, ignorando:
    - comentários ocultos (is_hidden=True) ou deletados (is_deleted=True)
    - comentários sem autor
    - contas recém-criadas (< min_account_age_days) para mitigar flood/brigading
    """
    if not post_ids:
        return {}
    ref_now = now or timezone.now()
    cutoff = ref_now - timedelta(days=min_account_age_days)
    rows = (
        Comment.objects.filter(
            post_id__in=post_ids,
            is_hidden=False,
            is_deleted=False,
            author__isnull=False,
            author__is_active=True,
            author__status="active",
            author__date_joined__lte=cutoff,
        )
        .values("post_id")
        .annotate(distinct_authors=Count("author_id", distinct=True))
    )
    return {row["post_id"]: int(row["distinct_authors"]) for row in rows}


def _collect_signal_counts(
    post_ids: Sequence[uuid.UUID],
    *,
    now: datetime,
    comment_counts_provider: Optional[
        Callable[[Sequence[uuid.UUID], datetime], dict[uuid.UUID, int]]
    ],
) -> dict[uuid.UUID, PostSignalCounts]:
    if not post_ids:
        return {}

    thresholds = get_internal_abuse_thresholds()
    trusted_cutoff = now - timedelta(days=thresholds.trusted_account_min_age_days)

    impressions_map = {
        row["post_id"]: int(row["cnt"])
        for row in PostImpression.objects.filter(
            post_id__in=post_ids,
            qualified=True,
            user__date_joined__lte=trusted_cutoff,
        )
        .values("post_id")
        .annotate(cnt=Count("id"))
    }
    saves_map = {
        row["post_id"]: int(row["cnt"])
        for row in PostBookmark.objects.filter(
            post_id__in=post_ids,
            user__date_joined__lte=trusted_cutoff,
        )
        .values("post_id")
        .annotate(cnt=Count("user_id", distinct=True))
    }
    likes_map = {
        row["post_id"]: int(row["cnt"])
        for row in PostLike.objects.filter(
            post_id__in=post_ids,
            user__date_joined__lte=trusted_cutoff,
        )
        .values("post_id")
        .annotate(cnt=Count("user_id", distinct=True))
    }

    if comment_counts_provider is not None:
        comments_map = comment_counts_provider(post_ids, now)
    else:
        comments_map = get_healthy_commenter_counts(post_ids, now=now)

    hides_map = {
        row["post_id"]: int(row["cnt"])
        for row in FeedFeedback.objects.filter(
            post_id__in=post_ids,
            feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
            user__date_joined__lte=trusted_cutoff,
        )
        .values("post_id")
        .annotate(cnt=Count("user_id", distinct=True))
    }

    str_post_ids = [str(pid) for pid in post_ids]
    reports_map: dict[uuid.UUID, int] = {}
    for row in (
        Report.objects.filter(
            target_type=Report.TargetType.POST,
            target_id__in=str_post_ids,
            reporter__date_joined__lte=trusted_cutoff,
        )
        .exclude(status=Report.Status.DISMISSED)
        .values("target_id")
        .annotate(cnt=Count("reporter_id", distinct=True))
    ):
        try:
            pid = uuid.UUID(row["target_id"])
        except ValueError:
            continue
        reports_map[pid] = int(row["cnt"])

    counts: dict[uuid.UUID, PostSignalCounts] = {}
    for pid in post_ids:
        counts[pid] = PostSignalCounts(
            post_id=pid,
            qualified_impressions=impressions_map.get(pid, 0),
            saves=saves_map.get(pid, 0),
            likes=likes_map.get(pid, 0),
            healthy_comments=comments_map.get(pid, 0),
            distinct_hides=hides_map.get(pid, 0),
            distinct_reports=reports_map.get(pid, 0),
        )
    return counts


def _build_snapshot_metrics(
    *,
    window_days: int,
    ref_now: datetime,
    ref_posts: Sequence[Post],
    counts_by_post: dict[uuid.UUID, PostSignalCounts],
) -> ReferenceSnapshot:
    ref_counts = [counts_by_post[p.id] for p in ref_posts if p.id in counts_by_post]
    total_impressions = sum(c.qualified_impressions for c in ref_counts)

    if total_impressions > 0:
        mu_save = min(1.0, sum(c.saves for c in ref_counts) / total_impressions)
        mu_like = min(1.0, sum(c.likes for c in ref_counts) / total_impressions)
        mu_hide = min(1.0, sum(c.distinct_hides for c in ref_counts) / total_impressions)
        mu_report = min(1.0, sum(c.distinct_reports for c in ref_counts) / total_impressions)
    else:
        mu_save = DEFAULT_MU_SAVE
        mu_like = DEFAULT_MU_LIKE
        mu_hide = DEFAULT_MU_HIDE
        mu_report = DEFAULT_MU_REPORT

    k_sats = [compute_healthy_convo_saturation(c.healthy_comments) for c in ref_counts]
    mu_healthy = (sum(k_sats) / len(k_sats)) if k_sats else 0.0

    save_rates = sorted(
        compute_smoothed_rate(events=c.saves, impressions=c.qualified_impressions, mu=mu_save)
        for c in ref_counts
    )
    like_rates = sorted(
        compute_smoothed_rate(events=c.likes, impressions=c.qualified_impressions, mu=mu_like)
        for c in ref_counts
    )
    healthy_sorted = sorted(k_sats)

    return ReferenceSnapshot(
        window_days=window_days,
        computed_at=ref_now,
        mu_save=mu_save,
        mu_like=mu_like,
        mu_healthy_convo=mu_healthy,
        mu_hide=mu_hide,
        mu_report=mu_report,
        sorted_save_rates=tuple(save_rates),
        sorted_like_rates=tuple(like_rates),
        sorted_healthy_convo=tuple(healthy_sorted),
        counts_by_post=counts_by_post,
    )


def build_reference_snapshot(
    *,
    posts: Optional[Iterable[Post]] = None,
    extra_posts: Optional[Iterable[Post]] = None,
    now: Optional[datetime] = None,
    window_days: int = REFERENCE_WINDOW_DAYS,
    comment_counts_provider: Optional[
        Callable[[Sequence[uuid.UUID], datetime], dict[uuid.UUID, int]]
    ] = None,
    use_cache: bool = False,
) -> ReferenceSnapshot:
    """
    Constrói o snapshot de referência (taxas médias mu e populações para percentis)
    sobre posts ativos dos últimos `window_days` dias, garantindo também contagens
    para `extra_posts` (ex.: candidatos in-network ou da janela estendida de 14d).
    Quando `use_cache=True` (e sem `posts`/`comment_counts_provider`), reutiliza o
    snapshot base público de 7d em cache por 600s e coleta sinais incrementalmente
    apenas para IDs de `extra_posts` ausentes no snapshot cacheado.
    """
    ref_now = now or timezone.now()
    window_cutoff = ref_now - timedelta(days=window_days)

    if posts is None and use_cache and comment_counts_provider is None:
        cache_key = (
            SNAPSHOT_CACHE_KEY
            if window_days == REFERENCE_WINDOW_DAYS
            else f"{SNAPSHOT_CACHE_KEY}:{window_days}"
        )
        base_snapshot = cache.get(cache_key)
        if base_snapshot is None:
            ref_posts = list(public_reference_posts_since(window_cutoff))
            base_counts = _collect_signal_counts(
                [p.id for p in ref_posts],
                now=ref_now,
                comment_counts_provider=None,
            )
            base_snapshot = _build_snapshot_metrics(
                window_days=window_days,
                ref_now=ref_now,
                ref_posts=ref_posts,
                counts_by_post=base_counts,
            )
            cache.set(cache_key, base_snapshot, SNAPSHOT_CACHE_TTL_SECONDS)

        if extra_posts is not None:
            missing_ids = list(
                dict.fromkeys(
                    ep.id for ep in extra_posts if ep.id not in base_snapshot.counts_by_post
                )
            )
            if missing_ids:
                missing_counts = _collect_signal_counts(
                    missing_ids,
                    now=ref_now,
                    comment_counts_provider=None,
                )
                return ReferenceSnapshot(
                    window_days=base_snapshot.window_days,
                    computed_at=base_snapshot.computed_at,
                    mu_save=base_snapshot.mu_save,
                    mu_like=base_snapshot.mu_like,
                    mu_healthy_convo=base_snapshot.mu_healthy_convo,
                    mu_hide=base_snapshot.mu_hide,
                    mu_report=base_snapshot.mu_report,
                    sorted_save_rates=base_snapshot.sorted_save_rates,
                    sorted_like_rates=base_snapshot.sorted_like_rates,
                    sorted_healthy_convo=base_snapshot.sorted_healthy_convo,
                    counts_by_post={**base_snapshot.counts_by_post, **missing_counts},
                )
        return base_snapshot

    if posts is None:
        ref_posts = list(public_reference_posts_since(window_cutoff))
        base_posts = ref_posts
    else:
        base_posts = list(posts)
        ref_posts = [p for p in base_posts if p.created_at >= window_cutoff]
        if not ref_posts:
            ref_posts = base_posts

    seen_ids = {p.id for p in base_posts}
    all_posts = list(base_posts)
    if extra_posts is not None:
        for ep in extra_posts:
            if ep.id not in seen_ids:
                seen_ids.add(ep.id)
                all_posts.append(ep)

    if not ref_posts and all_posts:
        ref_posts = all_posts

    all_ids = [p.id for p in all_posts]
    counts_by_post = _collect_signal_counts(
        all_ids,
        now=ref_now,
        comment_counts_provider=comment_counts_provider,
    )

    return _build_snapshot_metrics(
        window_days=window_days,
        ref_now=ref_now,
        ref_posts=ref_posts,
        counts_by_post=counts_by_post,
    )
