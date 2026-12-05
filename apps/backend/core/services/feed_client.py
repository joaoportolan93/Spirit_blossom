"""
Cliente HTTP desacoplado para o microsserviço de feed em Rust com Circuit Breaker.

Orquestrado por `core.services.feed.get_for_you_feed`:
- Só consulta o serviço externo quando `rust_feed_service` está ativo,
  `settings.FEED_SERVICE_URL` está configurado e o circuit breaker está fechado.
- Valida o payload de resposta contra `docs/api/feed-contract.json`.
- Em qualquer erro, timeout, status != 200 ou payload inválido, abre o circuit
  breaker por 60s e retorna `None` para fallback transparente no ranker Python.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Sequence

import jsonschema
import requests
from django.conf import settings
from django.core.cache import cache

from core.services.feature_flags import is_feature_enabled
from core.services.feed_constants import (
    FEED_SERVICE_CB_KEY,
    FEED_SERVICE_CB_TTL_SECONDS,
    FEED_SERVICE_TIMEOUT_SECONDS,
    FOR_YOU_SESSION_POOL_SIZE,
)

logger = logging.getLogger(__name__)

_FALLBACK_FEED_CONTRACT_SCHEMA: dict[str, Any] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "$id": "feed-contract.json",
    "title": "FeedResponse",
    "description": (
        "Contrato neutro do serviço de feed. "
        "Implementado em Python (M0\u2013M3) e Rust (Fase 1+)."
    ),
    "type": "object",
    "required": ["items"],
    "additionalProperties": False,
    "properties": {
        "items": {
            "type": "array",
            "items": {"$ref": "#/$defs/FeedItem"},
        },
        "next_cursor": {
            "description": (
                "Cursor opaco para keyset pagination. null quando não há próxima página."
            ),
            "type": ["string", "null"],
        },
    },
    "$defs": {
        "FeedItem": {
            "type": "object",
            "required": ["post_id", "reason"],
            "additionalProperties": False,
            "properties": {
                "post_id": {
                    "description": "UUID7 do post gerado pelo backend Django.",
                    "type": "string",
                    "format": "uuid",
                },
                "reason": {"$ref": "#/$defs/FeedReason"},
                "cursor": {
                    "description": (
                        "Cursor deste item para retomar a partir dele. null no último item."
                    ),
                    "type": ["string", "null"],
                },
                "explanation": {
                    "description": (
                        "Parâmetro opcional do motivo (ex.: o nome da hashtag). "
                        "NÃO é texto de interface: o frontend monta a frase traduzida a partir de "
                        "reason + explanation."
                    ),
                    "type": ["string", "null"],
                    "maxLength": 64,
                },
            },
        },
        "FeedReason": {
            "description": "Motivo pelo qual o post aparece no feed.",
            "type": "string",
            "enum": [
                "following",
                "recommended",
                "pinned",
                "explore",
                "hashtag_affinity",
                "saved_by_following",
                "new_author",
            ],
        },
    },
}

_CACHED_FEED_SCHEMA: Optional[dict[str, Any]] = None


def _get_feed_contract_schema() -> dict[str, Any]:
    """
    Carrega `docs/api/feed-contract.json` caminhando com segurança pelos diretórios
    ancestrais, com fallback embutido para ambientes containerizados.
    """
    global _CACHED_FEED_SCHEMA
    if _CACHED_FEED_SCHEMA is not None:
        return _CACHED_FEED_SCHEMA

    for parent in Path(__file__).resolve().parents:
        candidate = parent / "docs" / "api" / "feed-contract.json"
        if candidate.is_file():
            try:
                _CACHED_FEED_SCHEMA = json.loads(candidate.read_text(encoding="utf-8"))
                return _CACHED_FEED_SCHEMA
            except (OSError, ValueError):
                break

    _CACHED_FEED_SCHEMA = _FALLBACK_FEED_CONTRACT_SCHEMA
    return _CACHED_FEED_SCHEMA


def _serialize_candidate(candidate: Any) -> dict[str, Any]:
    if isinstance(candidate, dict):
        serialized: dict[str, Any] = {}
        for key, value in candidate.items():
            if isinstance(value, uuid.UUID):
                serialized[str(key)] = str(value)
            elif isinstance(value, datetime):
                serialized[str(key)] = value.isoformat()
            else:
                serialized[str(key)] = value
        if "post_id" in serialized and serialized["post_id"] is not None:
            serialized["post_id"] = str(serialized["post_id"])
        return serialized

    if hasattr(candidate, "id"):
        author_id = getattr(candidate, "author_id", None)
        created_at = getattr(candidate, "created_at", None)
        return {
            "post_id": str(candidate.id),
            "author_id": str(author_id) if author_id is not None else None,
            "created_at": created_at.isoformat() if created_at is not None else None,
        }

    return {"post_id": str(candidate)}


def _open_circuit_breaker() -> None:
    cache.set(FEED_SERVICE_CB_KEY, True, FEED_SERVICE_CB_TTL_SECONDS)


def fetch_for_you_from_rust(
    *,
    user,
    candidates: Sequence[Any],
    limit: int = FOR_YOU_SESSION_POOL_SIZE,
) -> Optional[list[dict[str, Any]]]:
    """
    Consulta o serviço Rust de ranking (`POST {FEED_SERVICE_URL}/v1/rank`).
    Retorna lista normalizada de itens validados pelo contrato ou `None` para fallback.
    """
    if not is_feature_enabled("rust_feed_service", user):
        return None

    base_url = (getattr(settings, "FEED_SERVICE_URL", "") or "").strip().rstrip("/")
    if not base_url:
        return None

    if cache.get(FEED_SERVICE_CB_KEY):
        return None

    payload = {
        "user_id": str(user.id),
        "limit": int(limit),
        "candidates": [_serialize_candidate(c) for c in candidates],
    }

    try:
        response = requests.post(
            f"{base_url}/v1/rank",
            json=payload,
            timeout=FEED_SERVICE_TIMEOUT_SECONDS,
        )
        if response.status_code != 200:
            logger.warning(
                "Rust feed service returned unexpected status %s; opening circuit breaker.",
                response.status_code,
            )
            _open_circuit_breaker()
            return None

        data = response.json()
        schema = _get_feed_contract_schema()
        jsonschema.validate(
            instance=data,
            schema=schema,
            format_checker=jsonschema.FormatChecker(),
        )

        return [
            {
                "post_id": str(uuid.UUID(str(item["post_id"]))),
                "reason": item["reason"],
                "explanation": item.get("explanation"),
            }
            for item in data["items"]
        ]
    except (
        requests.RequestException,
        ValueError,
        TypeError,
        jsonschema.ValidationError,
        OSError,
    ) as exc:
        logger.warning(
            "Rust feed service request/validation failed (%s); opening circuit breaker.",
            type(exc).__name__,
        )
        _open_circuit_breaker()
        return None
