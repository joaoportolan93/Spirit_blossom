"""
Testes test-first para Wave 11c — Parte 1 (Backend):
- B1: Embedder desacoplado (lazy torch), tasks Celery (embedding + limpeza 90d) e disparo pós-commit
- B2: Feedback `less_similar` (model/migration 0009, constantes, ranker com embedding e fallback conservador)
- B3: Endpoint DELETE /api/feed/history/ (LGPD)
- B4 & B5: Serialização de `post_removed` em GET /api/feed/feedback/ e `author_in_network` em POST /api/feed/feedback/
"""

from __future__ import annotations

import array
import ast
import io
import logging
import math
import pathlib
import sys
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from conftest import auth_client
from core.factories import (
    BlockFactory,
    FeedFeedbackFactory,
    FollowFactory,
    PostFactory,
    PostImpressionFactory,
    UserFactory,
)
from core.models import (
    Draft,
    FeedFeedback,
    Follow,
    Hashtag,
    Post,
    PostEmbedding,
    PostImpression,
    UserProfile,
)
from core.services.embeddings import (
    Embedder,
    EmbeddingsUnavailableError,
    FakeEmbedder,
    SentenceTransformerEmbedder,
    compute_and_store_post_embedding,
)
from core.services.feed import (
    clear_user_feed_history,
    get_for_you_feed,
    invalidate_user_feed_cache,
    list_user_feed_feedbacks,
)
from core.services.feed_constants import (
    LESS_SIMILAR_EMBED_THRESHOLD,
    LESS_SIMILAR_MAX_AGE_DAYS,
    LESS_SIMILAR_MAX_SIGNALS,
    LESS_SIMILAR_MIN_SHARED_TOKENS,
    LESS_SIMILAR_OUT_FACTOR,
    LESS_SIMILAR_TOKEN_JACCARD_MIN,
)
from core.services.feed_ranking import rank_for_you_detailed
from core.services.posts import create_post, publish_draft, update_post
from core.tasks import cleanup_old_feed_signals, compute_post_embedding

BACKEND_ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent.parent


def _age_user(user, days: int):
    user.__class__.objects.filter(pk=user.pk).update(
        date_joined=timezone.now() - timedelta(days=days)
    )
    user.refresh_from_db()
    return user


def _age_post(post, hours: float = 1.0):
    Post.objects.filter(pk=post.pk).update(created_at=timezone.now() - timedelta(hours=hours))
    post.refresh_from_db()
    return post


def _attach_tags(post, *tag_names: str):
    for raw in tag_names:
        name = raw.lstrip("#").strip().lower()
        tag, _ = Hashtag.objects.get_or_create(name=name)
        tag.posts.add(post)


def _make_vector_bytes(values: list[float]) -> bytes:
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    normalized = [v / norm for v in values]
    return array.array("f", normalized).tobytes()


def _decode_vec(raw_bytes: bytes) -> list[float]:
    arr = array.array("f")
    arr.frombytes(bytes(raw_bytes))
    return list(arr)


def _has_sentence_transformers() -> bool:
    try:
        import sentence_transformers  # noqa: F401
        import torch  # noqa: F401
    except ImportError:
        return False
    return True


@pytest.fixture(autouse=True)
def _clear_cache_between_tests():
    cache.clear()
    yield
    cache.clear()


# =============================================================================
# B1: Embedder desacoplado, Tasks Celery e Infra
# =============================================================================


@pytest.mark.django_db
class TestEmbeddingsModuleAndService:
    def test_fake_embedder_cumpre_protocolo_e_e_deterministico_sem_torch(self):
        embedder = FakeEmbedder()
        assert isinstance(embedder, Embedder)
        assert embedder.encode([]) == []

        v1 = embedder.encode(["Café especial e torra artesanal #cafe"])[0]
        v2 = embedder.encode(["Café especial e torra artesanal #cafe"])[0]
        v_rel = embedder.encode(["Torra artesanal de café especial em grãos"])[0]
        v_diff = embedder.encode(["Campeonato mundial de xadrez clássico"])[0]

        assert list(v1) == list(v2)
        norm = math.sqrt(sum(x * x for x in v1))
        assert math.isclose(norm, 1.0, rel_tol=1e-5)

        cos_rel = sum(a * b for a, b in zip(v1, v_rel))
        cos_diff = sum(a * b for a, b in zip(v1, v_diff))
        assert cos_rel > cos_diff
        assert "torch" not in sys.modules

    def test_sentence_transformer_embedder_lazy_sem_torch_e_erro_claro(self):
        embedder = SentenceTransformerEmbedder()
        assert embedder.model_name == "paraphrase-multilingual-MiniLM-L12-v2@sbert"
        assert embedder.encode([]) == []
        assert "torch" not in sys.modules

        with patch.dict(sys.modules, {"torch": None, "sentence_transformers": None}):
            SentenceTransformerEmbedder.clear_cache()
            with pytest.raises(EmbeddingsUnavailableError):
                embedder.encode(["Texto de teste"])

    @pytest.mark.skipif(
        not _has_sentence_transformers(),
        reason="torch/sentence-transformers não instalados neste ambiente",
    )
    def test_sentence_transformer_real_opcional(self):
        embedder = SentenceTransformerEmbedder()
        vecs = embedder.encode(["Bom dia mundo", "Olá universo"])
        assert len(vecs) == 2
        assert len(vecs[0]) == 384

    def test_compute_and_store_upsert_e_remove_nao_publico_ou_vazio(self):
        author = UserFactory()
        embedder = FakeEmbedder()
        post = PostFactory(
            author=author,
            visibility=Post.Visibility.PUBLIC,
            content_text="Receita de bolo de cenoura #culinaria",
        )
        _attach_tags(post, "culinaria")

        assert compute_and_store_post_embedding(post.id, embedder=embedder) is True
        emb = PostEmbedding.objects.get(post=post)
        assert emb.model_name == embedder.model_name
        first_vec = _decode_vec(emb.vector_bytes)
        assert math.isclose(math.sqrt(sum(x * x for x in first_vec)), 1.0, rel_tol=1e-5)

        # Edição atualiza vetor (upsert)
        post.content_text = "Astronomia observacional com telescópio #ciencia"
        post.save(update_fields=["content_text"])
        assert compute_and_store_post_embedding(post.id, embedder=embedder) is True
        emb.refresh_from_db()
        second_vec = _decode_vec(emb.vector_bytes)
        assert second_vec != first_vec

        # Virou não-público -> remove PostEmbedding
        post.visibility = Post.Visibility.CIRCLE
        post.save(update_fields=["visibility"])
        assert compute_and_store_post_embedding(post.id, embedder=embedder) is False
        assert not PostEmbedding.objects.filter(post=post).exists()

        # Re-cria e depois oculta via moderação -> remove PostEmbedding
        post.visibility = Post.Visibility.PUBLIC
        post.save(update_fields=["visibility"])
        assert compute_and_store_post_embedding(post.id, embedder=embedder) is True
        post.is_hidden = True
        post.save(update_fields=["is_hidden"])
        assert compute_and_store_post_embedding(post.id, embedder=embedder) is False
        assert not PostEmbedding.objects.filter(post=post).exists()

        # Post inexistente -> False
        assert compute_and_store_post_embedding(uuid.uuid4(), embedder=embedder) is False

        # Post público sem texto nem hashtag -> False e remove embedding prévio
        post.is_hidden = False
        post.content_text = "   "
        post.hashtags.clear()
        post.save(update_fields=["is_hidden", "content_text"])
        assert compute_and_store_post_embedding(post.id, embedder=embedder) is False
        assert not PostEmbedding.objects.filter(post=post).exists()


@pytest.mark.django_db(transaction=True)
class TestPostEmbeddingCeleryDispatch:
    def test_create_update_e_publish_draft_disparam_send_task_na_fila_feed(self):
        author = UserFactory()
        dispatched: list[tuple[tuple, dict]] = []

        def _fake_send_task(*args, **kwargs):
            dispatched.append((args, kwargs))

        with patch("core.services.posts.current_app.send_task", side_effect=_fake_send_task):
            pub_post = create_post(
                author=author,
                content_text="Post público para embedding #python",
                visibility=Post.Visibility.PUBLIC,
            )
            assert len(dispatched) == 1
            assert dispatched[0][0] == ("core.compute_post_embedding",)
            assert dispatched[0][1]["args"] == [str(pub_post.id)]
            assert dispatched[0][1]["queue"] == "feed"

            # Post de círculo NÃO agenda embedding
            create_post(
                author=author,
                content_text="Post privado de círculo",
                visibility=Post.Visibility.CIRCLE,
            )
            assert len(dispatched) == 1

            # Edição de post público agenda embedding
            update_post(
                post=pub_post,
                user=author,
                content_text="Post público editado #django",
            )
            assert len(dispatched) == 2
            assert dispatched[1][0] == ("core.compute_post_embedding",)
            assert dispatched[1][1]["args"] == [str(pub_post.id)]
            assert dispatched[1][1]["queue"] == "feed"

            # Publicação de rascunho público agenda embedding
            draft = Draft.objects.create(
                author=author,
                content_text="Rascunho público #rust",
                visibility=Post.Visibility.PUBLIC,
            )
            published = publish_draft(draft=draft, author=author)
            assert len(dispatched) == 3
            assert dispatched[2][1]["args"] == [str(published.id)]
            assert dispatched[2][1]["queue"] == "feed"


@pytest.mark.django_db
class TestCeleryTasksAndBeat:
    def test_compute_post_embedding_task_usa_embedder_e_ignora_dependencia_ausente(self, caplog):
        import core.tasks as tasks_mod

        assert compute_post_embedding.name == "core.compute_post_embedding"
        post = PostFactory(visibility=Post.Visibility.PUBLIC, content_text="Olá mundo #teste")

        with patch("core.services.embeddings.get_default_embedder", return_value=FakeEmbedder()):
            result = compute_post_embedding(str(post.id))
        assert result is True
        assert PostEmbedding.objects.filter(post=post).exists()

        # Sem dependências de embeddings instaladas -> loga ERROR 1x por processo e retorna False
        post2 = PostFactory(visibility=Post.Visibility.PUBLIC, content_text="Outro texto")
        post3 = PostFactory(visibility=Post.Visibility.PUBLIC, content_text="Terceiro texto")
        tasks_mod._missing_embeddings_logged = False
        with patch.dict(sys.modules, {"torch": None, "sentence_transformers": None}):
            SentenceTransformerEmbedder.clear_cache()
            with caplog.at_level(logging.WARNING, logger="core.tasks"):
                result_missing = compute_post_embedding(str(post2.id))
                result_missing_2 = compute_post_embedding(str(post3.id))
        assert result_missing is False
        assert result_missing_2 is False
        assert not PostEmbedding.objects.filter(post=post2).exists()
        error_records = [r for r in caplog.records if r.levelno == logging.ERROR]
        warning_records = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(error_records) == 1
        assert "INSTALL_EMBEDDINGS=true" in error_records[0].message
        assert len(warning_records) == 1

    def test_cleanup_old_feed_signals_remove_impressoes_maiores_que_90_dias(self):
        assert cleanup_old_feed_signals.name == "core.cleanup_old_feed_signals"
        settings_tree = ast.parse(
            (BACKEND_ROOT / "config" / "settings.py").read_text(encoding="utf-8")
        )
        beat_schedule_tasks: set[str] = set()
        for node in settings_tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "CELERY_BEAT_SCHEDULE" for t in node.targets
            ):
                if isinstance(node.value, ast.Dict):
                    for val in node.value.values:
                        if isinstance(val, ast.Dict):
                            for k, v in zip(val.keys, val.values):
                                if (
                                    isinstance(k, ast.Constant)
                                    and k.value == "task"
                                    and isinstance(v, ast.Constant)
                                ):
                                    beat_schedule_tasks.add(str(v.value))
        assert "core.cleanup_old_feed_signals" in beat_schedule_tasks

        user = UserFactory()
        p_old = PostFactory()
        p_recent = PostFactory()
        now = timezone.now()

        imp_old = PostImpressionFactory(user=user, post=p_old)
        PostImpression.objects.filter(pk=imp_old.pk).update(created_at=now - timedelta(days=91))
        imp_recent = PostImpressionFactory(user=user, post=p_recent)
        PostImpression.objects.filter(pk=imp_recent.pk).update(created_at=now - timedelta(days=89))

        fb = FeedFeedbackFactory(user=user, post=p_old)
        FeedFeedback.objects.filter(pk=fb.pk).update(created_at=now - timedelta(days=120))

        deleted_count = cleanup_old_feed_signals()
        assert deleted_count == 1
        assert not PostImpression.objects.filter(pk=imp_old.pk).exists()
        assert PostImpression.objects.filter(pk=imp_recent.pk).exists()
        assert FeedFeedback.objects.filter(pk=fb.pk).exists()


class TestEmbeddingsPackagingConfig:
    def test_separacao_requirements_dockerfile_e_compose(self):
        req_api = (BACKEND_ROOT / "requirements.txt").read_text(encoding="utf-8")
        assert "torch" not in req_api
        assert "sentence-transformers" not in req_api

        req_emb_path = BACKEND_ROOT / "requirements-embeddings.txt"
        assert req_emb_path.exists()
        req_emb = req_emb_path.read_text(encoding="utf-8")
        assert "https://download.pytorch.org/whl/cpu" in req_emb
        assert "torch" in req_emb
        assert "sentence-transformers" in req_emb
        assert "numpy" in req_emb

        dockerfile = (BACKEND_ROOT / "Dockerfile").read_text(encoding="utf-8")
        assert "ARG INSTALL_EMBEDDINGS=false" in dockerfile
        assert "requirements-embeddings.txt" in dockerfile
        assert 'ENTRYPOINT ["/entrypoint.sh"]' in dockerfile
        assert (BACKEND_ROOT / "entrypoint.sh").exists()
        assert (BACKEND_ROOT / ".dockerignore").exists()

        entrypoint = (BACKEND_ROOT / "entrypoint.sh").read_text(encoding="utf-8")
        assert "RUN_MIGRATIONS" in entrypoint
        assert "psycopg.connect" in entrypoint
        assert "gunicorn config.wsgi:application" in entrypoint

        compose = (REPO_ROOT / "infra" / "docker-compose.yml").read_text(encoding="utf-8")
        assert 'RUN_MIGRATIONS: "true"' in compose
        assert "command: celery -A config worker -l info -Q default\n" in compose
        assert "-Q default,feed" not in compose
        assert "worker-feed:" in compose
        assert "INSTALL_EMBEDDINGS: ${INSTALL_EMBEDDINGS:-true}" in compose
        assert "HF_HOME: /root/.cache/huggingface" in compose
        assert "hf_cache:" in compose
        assert "-Q feed --concurrency=1" in compose

        ci_yml = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        assert "INSTALL_EMBEDDINGS=false" in ci_yml


@pytest.mark.django_db
class TestEmbeddingsManagementCommands:
    def test_check_embeddings_sucesso_e_erro_quando_ausente(self):
        out = io.StringIO()
        with patch(
            "core.management.commands.check_embeddings.get_default_embedder",
            return_value=FakeEmbedder(),
        ):
            call_command("check_embeddings", stdout=out)
        assert "Embeddings OK:" in out.getvalue()
        assert "dim=64" in out.getvalue()

        with patch.dict(sys.modules, {"torch": None, "sentence_transformers": None}):
            SentenceTransformerEmbedder.clear_cache()
            with pytest.raises(CommandError):
                call_command("check_embeddings")

    def test_backfill_post_embeddings_lotes_retomavel_dry_run_e_async(self):
        author = UserFactory()
        p_pub1 = PostFactory(
            author=author, visibility=Post.Visibility.PUBLIC, content_text="Post A"
        )
        p_pub2 = PostFactory(
            author=author, visibility=Post.Visibility.PUBLIC, content_text="Post B"
        )
        p_circle = PostFactory(
            author=author, visibility=Post.Visibility.CIRCLE, content_text="Privado"
        )
        p_hidden = PostFactory(
            author=author,
            visibility=Post.Visibility.PUBLIC,
            is_hidden=True,
            content_text="Oculto",
        )

        # Dry-run não cria embeddings
        dry_out = io.StringIO()
        call_command("backfill_post_embeddings", "--dry-run", stdout=dry_out)
        assert "2 posts elegíveis" in dry_out.getvalue()
        assert PostEmbedding.objects.count() == 0

        # Inline backfill com --limit 1 processa 1, e segunda chamada retoma apenas o faltante
        out1 = io.StringIO()
        with patch(
            "core.management.commands.backfill_post_embeddings.get_default_embedder",
            return_value=FakeEmbedder(),
        ):
            call_command(
                "backfill_post_embeddings", "--limit", "1", "--batch-size", "1", stdout=out1
            )
            assert "1/1 embeddings gravados" in out1.getvalue()
            assert PostEmbedding.objects.count() == 1

            out2 = io.StringIO()
            call_command("backfill_post_embeddings", "--batch-size", "10", stdout=out2)
            assert "1/1 embeddings gravados" in out2.getvalue()

        assert PostEmbedding.objects.filter(post=p_pub1).exists()
        assert PostEmbedding.objects.filter(post=p_pub2).exists()
        assert not PostEmbedding.objects.filter(post=p_circle).exists()
        assert not PostEmbedding.objects.filter(post=p_hidden).exists()

        # --async com --all enfileira na fila feed
        dispatched: list[tuple[tuple, dict]] = []
        async_out = io.StringIO()
        with patch(
            "core.management.commands.backfill_post_embeddings.current_app.send_task",
            side_effect=lambda *a, **kw: dispatched.append((a, kw)),
        ):
            call_command("backfill_post_embeddings", "--all", "--async", stdout=async_out)
        assert len(dispatched) == 2
        assert all(kw["queue"] == "feed" for _, kw in dispatched)
        assert "2 tasks enviadas" in async_out.getvalue()


# =============================================================================
# B2: less_similar (Model, Constantes e Ranker)
# =============================================================================


@pytest.mark.django_db
class TestLessSimilarModelAndConstants:
    def test_constantes_less_similar_definidas(self):
        assert LESS_SIMILAR_OUT_FACTOR == 0.10
        assert LESS_SIMILAR_EMBED_THRESHOLD == 0.55
        assert LESS_SIMILAR_TOKEN_JACCARD_MIN == 0.40
        assert LESS_SIMILAR_MIN_SHARED_TOKENS == 2
        assert LESS_SIMILAR_MAX_SIGNALS == 50
        assert LESS_SIMILAR_MAX_AGE_DAYS == 90

    def test_model_less_similar_normaliza_value_e_respeita_unicidade(self):
        assert FeedFeedback.FeedbackType.LESS_SIMILAR == "less_similar"
        user = UserFactory()
        post = PostFactory()
        fb = FeedFeedback.objects.create(
            user=user,
            post=post,
            feedback_type=FeedFeedback.FeedbackType.LESS_SIMILAR,
        )
        assert fb.value == str(post.id)

        with pytest.raises(IntegrityError):
            with transaction.atomic():
                FeedFeedback.objects.create(
                    user=user,
                    post=post,
                    feedback_type=FeedFeedback.FeedbackType.LESS_SIMILAR,
                )


@pytest.mark.django_db
class TestLessSimilarRanking:
    def test_embedding_mesmo_modelo_penaliza_out_of_network_e_exclui_new_author_e_proprio_post(
        self,
    ):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=60)
        viewer.profile.preferred_hashtags = ["culinaria"]
        viewer.profile.save(update_fields=["preferred_hashtags"])

        origin_author = _age_user(UserFactory(), days=60)
        p_origin = _age_post(
            PostFactory(author=origin_author, content_text="Bolo de chocolate #culinaria"),
            hours=2,
        )
        PostEmbedding.objects.create(
            post=p_origin,
            model_name="paraphrase-multilingual-MiniLM-L12-v2@sbert",
            vector_bytes=_make_vector_bytes([1.0, 0.0, 0.0]),
        )

        # Feedback less_similar no p_origin + um registro órfão com post=NULL (deve ser ignorado sem erro)
        FeedFeedbackFactory(
            user=viewer,
            post=p_origin,
            feedback_type=FeedFeedback.FeedbackType.LESS_SIMILAR,
            value=str(p_origin.id),
        )
        FeedFeedbackFactory(
            user=viewer,
            post=None,
            feedback_type=FeedFeedback.FeedbackType.LESS_SIMILAR,
            value=str(uuid.uuid4()),
        )

        # Autor novo com post semanticamente semelhante -> deve ser penalizado e barrado de new_author_pool
        new_sim_author = _age_user(UserFactory(), days=5)
        p_sim = _age_post(
            PostFactory(author=new_sim_author, content_text="Torta doce #culinaria"),
            hours=1,
        )
        _attach_tags(p_sim, "culinaria")
        PostEmbedding.objects.create(
            post=p_sim,
            model_name="paraphrase-multilingual-MiniLM-L12-v2@sbert",
            vector_bytes=_make_vector_bytes([0.85, 0.52, 0.0]),  # cos ~ 0.85 >= 0.55
        )

        # Autor maduro com post não-semelhante
        other_author = _age_user(UserFactory(), days=60)
        p_diff = _age_post(
            PostFactory(author=other_author, content_text="Salada verde #culinaria"),
            hours=2,
        )
        _attach_tags(p_diff, "culinaria")
        PostEmbedding.objects.create(
            post=p_diff,
            model_name="paraphrase-multilingual-MiniLM-L12-v2@sbert",
            vector_bytes=_make_vector_bytes([0.0, 1.0, 0.0]),  # cos = 0.0
        )

        res = rank_for_you_detailed(user=viewer, now=now, limit=10)
        ids = [i.post_id for i in res.items]

        # Próprio post excluído via hidden_post_ids
        assert p_origin.id not in ids

        # Semelhante perdeu afinidade, foi excluído de new_author e ranqueou abaixo
        assert res.breakdowns[p_sim.id].has_less_similar is True
        assert res.breakdowns[p_sim.id].affinity == 0.0
        assert res.breakdowns[p_diff.id].has_less_similar is False
        assert ids.index(p_diff.id) < ids.index(p_sim.id)
        sim_item = next(i for i in res.items if i.post_id == p_sim.id)
        assert sim_item.reason != "new_author"

    def test_in_network_nao_sofre_penalidade_less_similar(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=60)
        followed = _age_user(UserFactory(), days=60)
        FollowFactory(follower=viewer, followed=followed)

        p_origin = _age_post(PostFactory(author=_age_user(UserFactory(), days=60)), hours=2)
        PostEmbedding.objects.create(
            post=p_origin,
            model_name="m1",
            vector_bytes=_make_vector_bytes([1.0, 0.0]),
        )
        FeedFeedbackFactory(
            user=viewer,
            post=p_origin,
            feedback_type=FeedFeedback.FeedbackType.LESS_SIMILAR,
            value=str(p_origin.id),
        )

        p_in_net = _age_post(PostFactory(author=followed, content_text="Post do seguido"), hours=1)
        PostEmbedding.objects.create(
            post=p_in_net,
            model_name="m1",
            vector_bytes=_make_vector_bytes([1.0, 0.0]),
        )

        res = rank_for_you_detailed(user=viewer, now=now, limit=10)
        bd = res.breakdowns[p_in_net.id]
        assert bd.in_network is True
        assert bd.affinity >= 0.35

    def test_embedding_compativel_abaixo_do_limiar_nao_cai_no_fallback_de_tokens(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=60)
        p_origin = _age_post(
            PostFactory(
                author=_age_user(UserFactory(), days=60),
                content_text="Receita especial chocolate morango",
            ),
            hours=2,
        )
        PostEmbedding.objects.create(
            post=p_origin,
            model_name="m1",
            vector_bytes=_make_vector_bytes([1.0, 0.0]),
        )
        FeedFeedbackFactory(
            user=viewer,
            post=p_origin,
            feedback_type=FeedFeedback.FeedbackType.LESS_SIMILAR,
            value=str(p_origin.id),
        )

        # Mesmo model_name, cosseno=0.0 (< 0.55), mesmo compartilhando tokens exatos -> NÃO penaliza!
        p_cand = _age_post(
            PostFactory(
                author=_age_user(UserFactory(), days=60),
                content_text="Receita especial chocolate morango",
            ),
            hours=1,
        )
        PostEmbedding.objects.create(
            post=p_cand,
            model_name="m1",
            vector_bytes=_make_vector_bytes([0.0, 1.0]),
        )

        res = rank_for_you_detailed(user=viewer, now=now, limit=10)
        assert res.breakdowns[p_cand.id].has_less_similar is False

    def test_model_name_diferente_usa_fallback_conservador_por_tokens(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=60)
        p_origin = _age_post(
            PostFactory(
                author=_age_user(UserFactory(), days=60),
                content_text="Receita bolo chocolate morango",
            ),
            hours=2,
        )
        PostEmbedding.objects.create(
            post=p_origin,
            model_name="modelo-a",
            vector_bytes=_make_vector_bytes([1.0, 0.0]),
        )
        FeedFeedbackFactory(
            user=viewer,
            post=p_origin,
            feedback_type=FeedFeedback.FeedbackType.LESS_SIMILAR,
            value=str(p_origin.id),
        )

        # model_name diferente + sem sobreposição de tokens -> NÃO penaliza mesmo com vetor igual
        p_diff_model_diff_text = _age_post(
            PostFactory(
                author=_age_user(UserFactory(), days=60),
                content_text="Telescópio espacial galáxia distante",
            ),
            hours=1,
        )
        PostEmbedding.objects.create(
            post=p_diff_model_diff_text,
            model_name="modelo-b",
            vector_bytes=_make_vector_bytes([1.0, 0.0]),
        )

        # model_name diferente (ou sem embedding) + alta sobreposição de tokens -> fallback penaliza
        p_token_match = _age_post(
            PostFactory(
                author=_age_user(UserFactory(), days=60),
                content_text="Bolo chocolate morango caseiro",
            ),
            hours=1,
        )

        # Apenas stopwords ou 1 token em comum -> NÃO penaliza
        p_stopwords = _age_post(
            PostFactory(
                author=_age_user(UserFactory(), days=60),
                content_text="Para isso com muito chocolate aqui hoje",
            ),
            hours=1,
        )

        res = rank_for_you_detailed(user=viewer, now=now, limit=10)
        assert res.breakdowns[p_diff_model_diff_text.id].has_less_similar is False
        assert res.breakdowns[p_token_match.id].has_less_similar is True
        assert res.breakdowns[p_stopwords.id].has_less_similar is False

    def test_respeita_limite_50_sinais_mais_recentes_e_janela_90_dias(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=60)
        origin_author = _age_user(UserFactory(), days=60)

        # Sinal expirado (> 90 dias) não deve penalizar
        p_expired_origin = PostFactory(
            author=origin_author,
            content_text="Orquídea rara amarela cultivo",
        )
        fb_expired = FeedFeedbackFactory(
            user=viewer,
            post=p_expired_origin,
            feedback_type=FeedFeedback.FeedbackType.LESS_SIMILAR,
            value=str(p_expired_origin.id),
        )
        FeedFeedback.objects.filter(pk=fb_expired.pk).update(created_at=now - timedelta(days=91))

        # 51 sinais recentes: o 51º mais antigo cai fora do limite N=50
        p_51_oldest = PostFactory(
            author=origin_author,
            content_text="Ciclismo montanha trilha pedal",
        )
        fb_oldest = FeedFeedbackFactory(
            user=viewer,
            post=p_51_oldest,
            feedback_type=FeedFeedback.FeedbackType.LESS_SIMILAR,
            value=str(p_51_oldest.id),
        )
        FeedFeedback.objects.filter(pk=fb_oldest.pk).update(created_at=now - timedelta(days=60))

        for idx in range(50):
            p_n = PostFactory(author=origin_author, content_text=f"Sinal neutro exclusivo_{idx}")
            fb_n = FeedFeedbackFactory(
                user=viewer,
                post=p_n,
                feedback_type=FeedFeedback.FeedbackType.LESS_SIMILAR,
                value=str(p_n.id),
            )
            FeedFeedback.objects.filter(pk=fb_n.pk).update(
                created_at=now - timedelta(days=1, minutes=50 - idx)
            )

        cand_author = _age_user(UserFactory(), days=60)
        p_cand_expired = _age_post(
            PostFactory(author=cand_author, content_text="Orquídea rara amarela jardim"),
            hours=1,
        )
        p_cand_51 = _age_post(
            PostFactory(author=cand_author, content_text="Ciclismo montanha trilha serra"),
            hours=1,
        )

        res = rank_for_you_detailed(user=viewer, now=now, limit=100)
        assert res.breakdowns[p_cand_expired.id].has_less_similar is False
        assert res.breakdowns[p_cand_51.id].has_less_similar is False

    @override_settings(FEED_LESS_SIMILAR_EMBED_THRESHOLD=0.90)
    def test_limiar_embedding_calibravel_via_settings(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=60)
        p_origin = PostFactory(author=_age_user(UserFactory(), days=60))
        PostEmbedding.objects.create(
            post=p_origin,
            model_name="m1",
            vector_bytes=_make_vector_bytes([1.0, 0.0]),
        )
        FeedFeedbackFactory(
            user=viewer,
            post=p_origin,
            feedback_type=FeedFeedback.FeedbackType.LESS_SIMILAR,
            value=str(p_origin.id),
        )

        p_cand = _age_post(PostFactory(author=_age_user(UserFactory(), days=60)), hours=1)
        PostEmbedding.objects.create(
            post=p_cand,
            model_name="m1",
            vector_bytes=_make_vector_bytes([0.75, 0.66]),  # cos ~ 0.75 (< 0.90)
        )

        res = rank_for_you_detailed(user=viewer, now=now, limit=10)
        assert res.breakdowns[p_cand.id].has_less_similar is False


# =============================================================================
# B3, B4 & B5: DELETE /api/feed/history/, post_removed e author_in_network
# =============================================================================


@pytest.mark.django_db
class TestFeedHistoryAndFeedbackEnhancements:
    def test_delete_feed_history_requer_auth(self):
        resp = APIClient().delete("/api/feed/history/")
        assert resp.status_code in (401, 403)

    def test_delete_feed_history_apaga_apenas_do_usuario_e_invalida_cache(self):
        user_a = UserFactory()
        user_b = UserFactory()
        post = PostFactory()

        PostImpressionFactory(user=user_a, post=post)
        FeedFeedbackFactory(user=user_a, post=post)
        imp_b = PostImpressionFactory(user=user_b, post=post)
        fb_b = FeedFeedbackFactory(user=user_b, post=post)

        invalidate_user_feed_cache(user_a.id)
        ver_key = f"feed:foryou:ver:{user_a.id}"
        v_before = int(cache.get(ver_key))
        cache.set(f"feed:foryou:ctrl:{user_a.id}", {"version": v_before, "post_ids": []}, 60)

        client_a = auth_client(user_a)
        res = client_a.delete("/api/feed/history/")
        assert res.status_code == status.HTTP_204_NO_CONTENT
        assert PostImpression.objects.filter(user=user_a).count() == 0
        assert FeedFeedback.objects.filter(user=user_a).count() == 0
        assert PostImpression.objects.filter(pk=imp_b.pk).exists()
        assert FeedFeedback.objects.filter(pk=fb_b.pk).exists()
        assert int(cache.get(ver_key)) > v_before
        assert cache.get(f"feed:foryou:ctrl:{user_a.id}") is None

        # Idempotente quando já está vazio
        res2 = client_a.delete("/api/feed/history/")
        assert res2.status_code == status.HTTP_204_NO_CONTENT

        # Service direto funciona igualmente
        PostImpressionFactory(user=user_a, post=post)
        clear_user_feed_history(user=user_a)
        assert PostImpression.objects.filter(user=user_a).count() == 0

    def test_get_feedback_expoe_post_removed_e_preserva_delete(self):
        viewer = UserFactory()
        p_keep = PostFactory(visibility=Post.Visibility.PUBLIC)
        p_del_hide = PostFactory(visibility=Post.Visibility.PUBLIC)
        p_del_sim = PostFactory(visibility=Post.Visibility.PUBLIC)

        fb_keep = FeedFeedbackFactory(
            user=viewer,
            post=p_keep,
            feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
            value=str(p_keep.id),
        )
        fb_removed_hide = FeedFeedbackFactory(
            user=viewer,
            post=p_del_hide,
            feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
            value=str(p_del_hide.id),
        )
        fb_removed_sim = FeedFeedbackFactory(
            user=viewer,
            post=p_del_sim,
            feedback_type=FeedFeedback.FeedbackType.LESS_SIMILAR,
            value=str(p_del_sim.id),
        )
        fb_tag = FeedFeedbackFactory(
            user=viewer,
            post=None,
            feedback_type=FeedFeedback.FeedbackType.LESS_HASHTAG,
            value="spam",
        )

        # Deleta os dois posts -> SET_NULL nos feedbacks
        p_del_hide.delete()
        p_del_sim.delete()

        client = auth_client(viewer)
        res = client.get("/api/feed/feedback/")
        assert res.status_code == status.HTTP_200_OK
        by_id = {item["id"]: item for item in res.json()["items"]}

        assert by_id[str(fb_keep.id)]["post_removed"] is False
        assert by_id[str(fb_removed_hide.id)]["post_id"] is None
        assert by_id[str(fb_removed_hide.id)]["post_removed"] is True
        assert by_id[str(fb_removed_sim.id)]["post_id"] is None
        assert by_id[str(fb_removed_sim.id)]["post_removed"] is True
        assert by_id[str(fb_tag.id)]["post_removed"] is False

        # Reversibilidade preservada (DELETE 204)
        assert (
            client.delete(f"/api/feed/feedback/{fb_removed_sim.id}/").status_code
            == status.HTTP_204_NO_CONTENT
        )

    def test_post_feedback_less_similar_e_author_in_network(self):
        viewer = UserFactory()
        followed_author = UserFactory()
        pending_author = UserFactory()
        stranger_author = UserFactory()
        blocked_author = UserFactory()

        FollowFactory(follower=viewer, followed=followed_author, status=Follow.Status.ACTIVE)
        FollowFactory(follower=viewer, followed=pending_author, status=Follow.Status.PENDING)
        BlockFactory(blocker=blocked_author, blocked=viewer)

        p_followed = PostFactory(author=followed_author, visibility=Post.Visibility.PUBLIC)
        p_pending = PostFactory(author=pending_author, visibility=Post.Visibility.PUBLIC)
        p_stranger = PostFactory(author=stranger_author, visibility=Post.Visibility.PUBLIC)
        p_blocked = PostFactory(author=blocked_author, visibility=Post.Visibility.PUBLIC)

        client = auth_client(viewer)

        r_in = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "less_similar", "post_id": str(p_followed.id)},
            format="json",
        )
        assert r_in.status_code == status.HTTP_201_CREATED
        assert r_in.json()["feedback_type"] == "less_similar"
        assert r_in.json()["post_id"] == str(p_followed.id)
        assert r_in.json()["post_removed"] is False
        assert r_in.json()["author_in_network"] is True

        # Idempotente (200)
        r_dup = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "less_similar", "value": str(p_followed.id)},
            format="json",
        )
        assert r_dup.status_code == status.HTTP_200_OK
        assert r_dup.json()["author_in_network"] is True

        # Follow pendente não conta como in-network
        r_pend = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "less_similar", "post_id": str(p_pending.id)},
            format="json",
        )
        assert r_pend.status_code == status.HTTP_201_CREATED
        assert r_pend.json()["author_in_network"] is False

        # Out-of-network -> author_in_network False
        r_out = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "hide_post", "post_id": str(p_stranger.id)},
            format="json",
        )
        assert r_out.status_code == status.HTTP_201_CREATED
        assert r_out.json()["author_in_network"] is False

        # Post bloqueado / privado / inexistente -> 400 (tanto via post_id quanto via value)
        priv_author = UserFactory()
        priv_profile, _ = UserProfile.objects.get_or_create(user=priv_author)
        priv_profile.is_private = True
        priv_profile.save(update_fields=["is_private"])
        p_private = PostFactory(author=priv_author, visibility=Post.Visibility.PUBLIC)

        for payload in (
            {"feedback_type": "less_similar", "post_id": str(p_blocked.id)},
            {"feedback_type": "less_similar", "value": str(p_blocked.id)},
            {"feedback_type": "less_similar", "post_id": str(p_private.id)},
            {"feedback_type": "less_similar", "value": str(p_private.id)},
            {"feedback_type": "less_similar", "post_id": str(uuid.uuid4())},
            {"feedback_type": "less_similar", "value": str(uuid.uuid4())},
        ):
            assert client.post("/api/feed/feedback/", payload, format="json").status_code == (
                status.HTTP_400_BAD_REQUEST
            )

        # Post ocultado por less_similar sai imediatamente do For You
        res_feed = get_for_you_feed(user=viewer, limit=10)
        feed_ids = {item["post_id"] for item in res_feed["items"]}
        assert str(p_followed.id) not in feed_ids
        assert str(p_stranger.id) not in feed_ids

    def test_auth_me_e_session_expoem_algorithmic_feed_enabled_fv8(self):
        user = UserFactory()
        client = auth_client(user)

        r_me = client.get("/api/auth/me/")
        assert r_me.status_code == status.HTTP_200_OK
        assert r_me.json()["algorithmic_feed_enabled"] is True

        r_session = client.get("/api/auth/session/")
        assert r_session.status_code == status.HTTP_200_OK
        assert r_session.json()["authenticated"] is True
        assert r_session.json()["user"]["algorithmic_feed_enabled"] is True

        r_patch = client.patch(
            "/api/users/settings/",
            {"algorithmic_feed_enabled": False},
            format="json",
        )
        assert r_patch.status_code == status.HTTP_200_OK

        assert client.get("/api/auth/me/").json()["algorithmic_feed_enabled"] is False
        assert client.get("/api/auth/session/").json()["user"]["algorithmic_feed_enabled"] is False

    def test_get_feedback_expoe_author_username_e_post_excerpt_apenas_quando_visivel_fv5(
        self, django_assert_num_queries
    ):
        viewer = UserFactory()
        pub_author = UserFactory(username="autorpublico")
        priv_author = UserFactory(username="autorprivado")
        blocked_author = UserFactory(username="autorbloqueado")
        less_author_target = UserFactory(username="autormenos")

        p_visible = PostFactory(
            author=pub_author,
            visibility=Post.Visibility.PUBLIC,
            content_text="Texto público bem claro para testar o trecho curto do feed.",
        )
        p_becomes_private = PostFactory(
            author=priv_author,
            visibility=Post.Visibility.PUBLIC,
            content_text="Segredo que ficou privado depois.",
        )
        p_becomes_hidden = PostFactory(
            author=pub_author,
            visibility=Post.Visibility.PUBLIC,
            content_text="Conteúdo removido pela moderação.",
        )
        p_less_author = PostFactory(
            author=less_author_target,
            visibility=Post.Visibility.PUBLIC,
            content_text="Post do autor reduzido.",
        )

        fb_vis = FeedFeedbackFactory(
            user=viewer,
            post=p_visible,
            feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
            value=str(p_visible.id),
        )
        fb_priv = FeedFeedbackFactory(
            user=viewer,
            post=p_becomes_private,
            feedback_type=FeedFeedback.FeedbackType.LESS_SIMILAR,
            value=str(p_becomes_private.id),
        )
        fb_hidden = FeedFeedbackFactory(
            user=viewer,
            post=p_becomes_hidden,
            feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
            value=str(p_becomes_hidden.id),
        )
        fb_la = FeedFeedbackFactory(
            user=viewer,
            post=p_less_author,
            feedback_type=FeedFeedback.FeedbackType.LESS_AUTHOR,
            value=str(less_author_target.id),
        )
        fb_la_blocked = FeedFeedbackFactory(
            user=viewer,
            post=None,
            feedback_type=FeedFeedback.FeedbackType.LESS_AUTHOR,
            value=str(blocked_author.id),
        )

        # Transições após criação do feedback: privado, oculto e bloqueado
        priv_profile = UserProfile.objects.get(user=priv_author)
        priv_profile.is_private = True
        priv_profile.save(update_fields=["is_private"])
        Post.objects.filter(pk=p_becomes_hidden.pk).update(is_hidden=True)
        BlockFactory(blocker=blocked_author, blocked=viewer)
        p_less_author.delete()

        # Consulta em lote sem N+1
        with django_assert_num_queries(4):
            list_user_feed_feedbacks(user=viewer)

        client = auth_client(viewer)
        res = client.get("/api/feed/feedback/")
        assert res.status_code == status.HTTP_200_OK
        by_id = {item["id"]: item for item in res.json()["items"]}

        assert by_id[str(fb_vis.id)]["author_username"] == "autorpublico"
        assert "Texto público bem claro" in by_id[str(fb_vis.id)]["post_excerpt"]

        # Post virou privado ou ocultado pela moderação -> NÃO vaza trecho nem autor
        assert by_id[str(fb_priv.id)]["post_excerpt"] is None
        assert by_id[str(fb_priv.id)]["author_username"] is None
        assert by_id[str(fb_hidden.id)]["post_excerpt"] is None
        assert by_id[str(fb_hidden.id)]["author_username"] is None

        # less_author preserva author_username mesmo se post original foi apagado, salvo bloqueio
        assert by_id[str(fb_la.id)]["author_username"] == "autormenos"
        assert by_id[str(fb_la_blocked.id)]["author_username"] is None
