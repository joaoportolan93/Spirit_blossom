"""
Serviço de embeddings semânticos desacoplado (ADR-N9 / Wave 11c).

- Protocolo `Embedder` para desacoplar o cálculo do ranker e dos testes.
- `SentenceTransformerEmbedder` com import 100% lazy de `torch` e `sentence_transformers`
  (truncamento em 128 tokens conforme ADR-N9).
- `FakeEmbedder` determinístico por hash de tokens para a suíte pytest sem GPU/PyTorch.
"""

from __future__ import annotations

import array
import hashlib
import math
import os
import re
import unicodedata
from functools import lru_cache
from typing import Optional, Protocol, Sequence, runtime_checkable

from django.conf import settings
from django.utils import timezone

from core.models import Post, PostEmbedding
from core.services.posts import get_post_for_embedding

SBERT_BASE_MODEL_NAME = "paraphrase-multilingual-MiniLM-L12-v2"
SBERT_MODEL_NAME = f"{SBERT_BASE_MODEL_NAME}@sbert"
SBERT_MAX_SEQ_LENGTH = 128

_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


class EmbeddingsUnavailableError(RuntimeError):
    """Erro levantado quando as dependências opcionais de embeddings não estão instaladas."""


@runtime_checkable
class Embedder(Protocol):
    """Contrato mínimo de um gerador de vetores normalizados em float32."""

    model_name: str

    def encode(self, texts: Sequence[str]) -> list[array.array | list[float]]: ...


def _normalize_to_float32_array(values: Sequence[float]) -> array.array:
    arr = array.array("f", (float(v) for v in values))
    norm = math.sqrt(sum(v * v for v in arr))
    if norm > 0.0:
        return array.array("f", (v / norm for v in arr))
    return arr


@lru_cache(maxsize=1)
def _load_sbert_backend():  # pragma: no cover
    """Carrega torch e SentenceTransformer em singleton lazy apenas no worker de embeddings."""
    try:
        import torch
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise EmbeddingsUnavailableError(
            "Dependências 'torch' e 'sentence-transformers' não estão instaladas."
        ) from exc

    revision = (
        getattr(settings, "FEED_EMBEDDINGS_REVISION", None)
        or os.environ.get("FEED_EMBEDDINGS_REVISION")
        or ""
    ).strip() or None
    model_kwargs = {"revision": revision} if revision else {}
    model = SentenceTransformer(SBERT_BASE_MODEL_NAME, device="cpu", **model_kwargs)
    model.max_seq_length = SBERT_MAX_SEQ_LENGTH
    return torch, model


class SentenceTransformerEmbedder:
    """Embedder CPU-only baseado em MiniLM-L12-v2 com import lazy."""

    model_name: str = SBERT_MODEL_NAME

    @classmethod
    def clear_cache(cls) -> None:
        """Limpa o singleton em cache (útil para testes e recarga)."""
        _load_sbert_backend.cache_clear()

    def _encode_loaded(self, texts: list[str]) -> list[array.array]:  # pragma: no cover
        torch, model = _load_sbert_backend()
        with torch.no_grad():
            raw_vectors = model.encode(
                texts,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        return [_normalize_to_float32_array(vec.tolist()) for vec in raw_vectors]

    def encode(self, texts: Sequence[str]) -> list[array.array]:
        """Codifica textos em vetores float32 L2-normalizados."""
        items = list(texts)
        if not items:
            return []
        return self._encode_loaded(items)


class FakeEmbedder:
    """Embedder determinístico por feature hashing de tokens para testes sem PyTorch."""

    def __init__(
        self,
        *,
        model_name: str = "fake-hash-embedder@test",
        dim: int = 64,
    ) -> None:
        self.model_name = model_name
        self.dim = max(8, int(dim))

    def encode(self, texts: Sequence[str]) -> list[array.array]:
        """Gera vetores float32 determinísticos e L2-normalizados por hash SHA-256."""
        result: list[array.array] = []
        for raw_text in texts:
            buckets = [0.0] * self.dim
            normalized = unicodedata.normalize("NFC", raw_text or "").lower()
            tokens = _TOKEN_RE.findall(normalized)
            for token in tokens:
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                idx = int.from_bytes(digest[:4], "big") % self.dim
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                buckets[idx] += sign
            if not tokens:
                digest = hashlib.sha256(normalized.encode("utf-8")).digest()
                idx = int.from_bytes(digest[:4], "big") % self.dim
                buckets[idx] = 1.0
            result.append(_normalize_to_float32_array(buckets))
        return result


def get_default_embedder() -> Embedder:
    """Retorna o embedder padrão de produção (lazy)."""
    return SentenceTransformerEmbedder()


def build_post_embedding_text(post: Post) -> str:
    """Monta a entrada textual de embedding combinando texto do post e hashtags normalizadas."""
    base_text = unicodedata.normalize("NFC", post.content_text or "").strip()
    tags = sorted(
        {
            t
            for h in post.hashtags.all()
            if (t := unicodedata.normalize("NFC", h.name).lstrip("#").strip().lower())
        }
    )
    if not base_text:
        return " ".join(tags)
    if not tags:
        return base_text
    lower_base = base_text.lower()
    extra_tags = [t for t in tags if t not in lower_base]
    return f"{base_text} {' '.join(extra_tags)}".strip() if extra_tags else base_text


def compute_and_store_post_embedding(
    post_id,
    *,
    embedder: Optional[Embedder] = None,
) -> bool:
    """
    Calcula e faz upsert de `PostEmbedding` apenas para posts públicos ativos.
    Remove eventual `PostEmbedding` se o post estiver ausente, não-público, oculto,
    expirado ou sem conteúdo textual/hashtags.
    """
    post = get_post_for_embedding(post_id)
    if (
        post is None
        or post.visibility != Post.Visibility.PUBLIC
        or post.is_hidden
        or post.is_expired
    ):
        PostEmbedding.objects.filter(post_id=post_id).delete()
        return False

    text = build_post_embedding_text(post)
    if not text:
        PostEmbedding.objects.filter(post_id=post.id).delete()
        return False

    active_embedder = embedder or get_default_embedder()
    vectors = active_embedder.encode([text])
    if not vectors:
        return False

    unit_vec = _normalize_to_float32_array(vectors[0])
    PostEmbedding.objects.update_or_create(
        post=post,
        defaults={
            "vector_bytes": unit_vec.tobytes(),
            "model_name": active_embedder.model_name,
            "computed_at": timezone.now(),
        },
    )
    return True
