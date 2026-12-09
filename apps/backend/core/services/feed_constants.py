"""
Constantes públicas versionadas do motor ético "Para Você" (Rev 3 — Caminho A).

Este módulo concentra apenas pesos, meias-vidas, cotas e parâmetros transparentes
publicáveis (spec Rev 3 §10). Limiares internos anti-abuso e anti-coordenação são
lidos dinamicamente de `django.conf.settings` / variáveis de ambiente.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from django.conf import settings

# Versão pública dos parâmetros de ranking (changelog rastreável)
FEED_WEIGHTS_VERSION = "rev3-f0"

# Pesos da fórmula Rev 3 (§6)
WEIGHT_AFFINITY = 3.0  # W_a: afinidade usuário ↔ autor/hashtag/embedding
WEIGHT_SAVE = 3.0  # W_s: taxa suavizada de salvamentos (3x curtidas)
WEIGHT_LIKE = 1.0  # W_c: taxa suavizada de curtidas
WEIGHT_HEALTHY_CONVO = 1.0  # W_k: conversa saudável saturada
WEIGHT_HIDE = 5.0  # W_h: taxa suavizada normalizada de ocultações
WEIGHT_REPORT = 8.0  # W_r: taxa suavizada normalizada de denúncias

# Suavização Bayesiana e saturação de conversa saudável
SMOOTHING_ALPHA = 100.0  # força do prior em impressões qualificadas
HEALTHY_CONVO_CAP = 20  # teto de comentaristas distintos para K_sat = 1.0
HEALTHY_CONVO_MIN_ACCOUNT_AGE_DAYS = 7  # mitiga flood de contas recém-criadas

# Decaimentos temporais e fadiga
DEFAULT_FRESHNESS_HALFLIFE_HOURS = 48.0
AUTHOR_REPEAT_GAMMA = 0.5  # multiplicador gamma^(n-1) para autor repetido na página
LESS_AUTHOR_HALFLIFE_DAYS = 30.0  # meia-vida da penalidade individual (D2)
LESS_AUTHOR_MAX_AGE_DAYS = 90.0  # horizonte máximo de validade do feedback less_author
LESS_AUTHOR_MIN_FACTOR = 0.15  # fator multiplicativo imediato para less_author (t=0)
LESS_HASHTAG_OUT_FACTOR = 0.10  # penalidade multiplicativa out-of-network para hashtag rejeitada
LESS_SIMILAR_OUT_FACTOR = 0.10  # penalidade multiplicativa out-of-network para post semelhante
LESS_SIMILAR_EMBED_THRESHOLD = 0.55  # limiar de cosseno (calibrável via settings)
LESS_SIMILAR_TOKEN_JACCARD_MIN = 0.40  # fallback conservador por tokens sem stopwords
LESS_SIMILAR_MIN_SHARED_TOKENS = 2
LESS_SIMILAR_MAX_SIGNALS = 50
LESS_SIMILAR_MAX_AGE_DAYS = 90

# Janelas, deduplicação, diversidade e cotas
REFERENCE_WINDOW_DAYS = 7  # janela da população de referência (mu e percentis)
CANDIDATE_WINDOW_DAYS = 14  # janela padrão de busca de candidatos
SEEN_DEDUP_DAYS = 14  # janela de deduplicação por impressão já vista
AUTHOR_PAGE_CAP = 2  # máximo de posts por autor na mesma página
IN_NETWORK_SHARE = 0.50  # mix alvo ~50/50 dentro/fora da rede
NEW_AUTHOR_EXPLORATION_SHARE = 0.10  # cota máxima de 10% para autores novos
NEW_AUTHOR_MAX_ACCOUNT_AGE_DAYS = 30
NEW_AUTHOR_MAX_POSTS = 5
COLD_START_ENGAGEMENT_THRESHOLD = 5
USER_AFFINITY_WINDOW_DAYS = 30
MAX_EXPLANATION_LENGTH = 64
MAX_HASHTAG_EXPLANATION_LENGTH = 50

# Cache, sessão, circuit breaker e limites operacionais (Wave 11b)
SNAPSHOT_CACHE_KEY = "feed:reference_snapshot:v1"
SNAPSHOT_CACHE_TTL_SECONDS = 600
FOR_YOU_SESSION_TTL_SECONDS = 600
FOR_YOU_SESSION_POOL_SIZE = 100
CONTROL_SLICE_RATIO = 0.02
FEED_SERVICE_TIMEOUT_SECONDS = 0.15
FEED_SERVICE_CB_KEY = "feed:rust_cb_open"
FEED_SERVICE_CB_TTL_SECONDS = 60
MAX_PREFERRED_HASHTAGS = 20
MAX_IMPRESSIONS_BATCH = 50


@dataclass(frozen=True)
class InternalAbuseThresholds:
    """
    Limiares internos anti-abuso lidos de settings/ambiente em tempo de execução.
    Mantidos fora dos parâmetros públicos publicados para evitar otimização adversarial.
    """

    hide_rate_limit: float
    report_rate_limit: float
    trusted_account_min_age_days: int
    new_author_min_age_hours: int
    min_suppression_signals: int


def get_freshness_halflife_hours() -> float:
    """Retorna a meia-vida de frescor configurada em settings (padrão 48h)."""
    raw = getattr(settings, "FEED_FRESHNESS_HALFLIFE_HOURS", DEFAULT_FRESHNESS_HALFLIFE_HOURS)
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_FRESHNESS_HALFLIFE_HOURS
    return val if val > 0 else DEFAULT_FRESHNESS_HALFLIFE_HOURS


def get_less_similar_embed_threshold() -> float:
    """Retorna o limiar de cosseno para `less_similar` (padrão 0.55)."""
    raw = getattr(settings, "FEED_LESS_SIMILAR_EMBED_THRESHOLD", LESS_SIMILAR_EMBED_THRESHOLD)
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return LESS_SIMILAR_EMBED_THRESHOLD
    return val if 0.0 < val <= 1.0 else LESS_SIMILAR_EMBED_THRESHOLD


def _read_float_setting(name: str, env_name: str, fallback: float) -> float:
    val = getattr(settings, name, None)
    if val is None:
        val = os.environ.get(env_name)
    if val is None:
        return fallback
    try:
        parsed = float(val)
    except (TypeError, ValueError):
        return fallback
    return parsed if parsed > 0 else fallback


def _read_int_setting(name: str, env_name: str, fallback: int) -> int:
    val = getattr(settings, name, None)
    if val is None:
        val = os.environ.get(env_name)
    if val is None:
        return fallback
    try:
        parsed = int(val)
    except (TypeError, ValueError):
        return fallback
    return parsed if parsed >= 0 else fallback


def get_internal_abuse_thresholds() -> InternalAbuseThresholds:
    """Lê limiares internos de settings/env com fallbacks operacionais seguros."""
    return InternalAbuseThresholds(
        hide_rate_limit=_read_float_setting("FEED_HIDE_RATE_LIMIT", "FEED_HIDE_RATE_LIMIT", 0.05),
        report_rate_limit=_read_float_setting(
            "FEED_REPORT_RATE_LIMIT", "FEED_REPORT_RATE_LIMIT", 0.02
        ),
        trusted_account_min_age_days=_read_int_setting(
            "FEED_TRUSTED_ACCOUNT_MIN_AGE_DAYS", "FEED_TRUSTED_ACCOUNT_MIN_AGE_DAYS", 7
        ),
        new_author_min_age_hours=_read_int_setting(
            "FEED_NEW_AUTHOR_MIN_AGE_HOURS", "FEED_NEW_AUTHOR_MIN_AGE_HOURS", 24
        ),
        min_suppression_signals=max(
            1,
            _read_int_setting("FEED_MIN_SUPPRESSION_SIGNALS", "FEED_MIN_SUPPRESSION_SIGNALS", 6),
        ),
    )


def get_public_feed_parameters() -> dict[str, float | int | str]:
    """Snapshot serializável dos parâmetros públicos para transparência."""
    return {
        "weights_version": FEED_WEIGHTS_VERSION,
        "weight_affinity": WEIGHT_AFFINITY,
        "weight_save": WEIGHT_SAVE,
        "weight_like": WEIGHT_LIKE,
        "weight_healthy_convo": WEIGHT_HEALTHY_CONVO,
        "weight_hide": WEIGHT_HIDE,
        "weight_report": WEIGHT_REPORT,
        "smoothing_alpha": SMOOTHING_ALPHA,
        "healthy_convo_cap": HEALTHY_CONVO_CAP,
        "freshness_halflife_hours": get_freshness_halflife_hours(),
        "author_repeat_gamma": AUTHOR_REPEAT_GAMMA,
        "author_page_cap": AUTHOR_PAGE_CAP,
        "in_network_share": IN_NETWORK_SHARE,
        "new_author_exploration_share": NEW_AUTHOR_EXPLORATION_SHARE,
    }
