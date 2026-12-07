"""
Testes test-first (Marco 3 — Wave 11b Passo 3b) para:
- R1: Cache do snapshot 7d com cálculo incremental de extra_posts, pool_limit e supressão extrema
- R3: Cliente Rust (feed_client.py) com JSON Schema e circuit breaker 60s + fallback transparente
- R2/R4/R5: Endpoints /api/feed/for-you/, /api/feed/feedback/, /api/feed/impressions/,
  /api/feed/transparency/, /api/users/settings/ e invariantes de segurança LGPD / anti-IDOR.
"""

from __future__ import annotations

import json
import pathlib
import uuid
from datetime import timedelta
from unittest.mock import MagicMock, patch

import jsonschema
import pytest
import requests
from django.core.cache import cache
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
    UserFactory,
)
from core.models import (
    Block,
    FeatureFlag,
    FeedFeedback,
    Follow,
    Hashtag,
    Mute,
    Post,
    PostBookmark,
    PostImpression,
    PostLike,
    Report,
    UserProfile,
)
from core.services import feed_client, feed_stats
from core.services.feed import (
    get_for_you_feed,
    invalidate_user_feed_cache,
    record_feed_feedback,
    record_feed_impressions,
)
from core.services.feed_client import fetch_for_you_from_rust
from core.services.feed_constants import (
    FEED_SERVICE_CB_KEY,
    FEED_SERVICE_CB_TTL_SECONDS,
    FEED_SERVICE_TIMEOUT_SECONDS,
    FEED_WEIGHTS_VERSION,
    FOR_YOU_SESSION_POOL_SIZE,
    MAX_IMPRESSIONS_BATCH,
    MAX_PREFERRED_HASHTAGS,
    SNAPSHOT_CACHE_KEY,
)
from core.services.feed_ranking import rank_for_you_detailed
from core.services.feed_stats import build_reference_snapshot
from core.services.social import block_user, mute_user, unblock_user, unmute_user

SCHEMA_PATH = (
    pathlib.Path(__file__).resolve().parent.parent.parent.parent
    / "docs"
    / "api"
    / "feed-contract.json"
)


@pytest.fixture(autouse=True)
def _clear_cache_around_tests():
    """Garante isolamento total de SNAPSHOT_CACHE_KEY, CB e versões de sessão entre testes."""
    cache.clear()
    yield
    cache.clear()


def _load_feed_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _age_user(user, days: int):
    user.__class__.objects.filter(pk=user.pk).update(
        date_joined=timezone.now() - timedelta(days=days)
    )
    user.refresh_from_db()
    return user


def _age_post(post, days: int = 0, hours: float = 0.0):
    Post.objects.filter(pk=post.pk).update(
        created_at=timezone.now() - timedelta(days=days, hours=hours)
    )
    post.refresh_from_db()
    return post


def _make_private(user):
    profile, _ = UserProfile.objects.get_or_create(user=user)
    profile.is_private = True
    profile.save(update_fields=["is_private"])
    if hasattr(user, "__dict__") and "profile" in user.__dict__:
        del user.__dict__["profile"]
    return profile


def _attach_tags(post, *tag_names: str):
    for raw in tag_names:
        name = raw.lstrip("#").strip().lower()
        tag, _ = Hashtag.objects.get_or_create(name=name)
        tag.posts.add(post)


def _enable_rust_flag(*, enabled: bool = True):
    flag, _ = FeatureFlag.objects.update_or_create(
        key="rust_feed_service",
        defaults={"is_enabled": enabled, "rollout_percentage": 100 if enabled else 0},
    )
    return flag


# =============================================================================
# 1. R1 — Snapshot Cache (com extra_posts incremental) & Ajustes no Ranker
# =============================================================================


@pytest.mark.django_db
class TestR1SnapshotCacheAndRanker:
    def test_snapshot_cache_reutiliza_base_e_calcula_incrementalmente_apenas_missing_ids(self):
        now = timezone.now()
        pub_author = _age_user(UserFactory(), days=30)
        priv_author = _age_user(UserFactory(), days=30)
        _make_private(priv_author)

        # Post público recente (entra no snapshot base 7d)
        p_public = PostFactory(author=pub_author, visibility=Post.Visibility.PUBLIC)
        PostBookmark.objects.create(user=_age_user(UserFactory(), days=20), post=p_public)

        # Post de 10 dias atrás (fora da janela 7d) e post privado (fora do público)
        p_old = _age_post(
            PostFactory(author=pub_author, visibility=Post.Visibility.PUBLIC), days=10
        )
        p_priv = PostFactory(author=priv_author, visibility=Post.Visibility.PUBLIC)

        for _ in range(2):
            PostBookmark.objects.create(user=_age_user(UserFactory(), days=20), post=p_old)
        PostLike.objects.create(user=_age_user(UserFactory(), days=20), post=p_old)
        PostLike.objects.create(user=_age_user(UserFactory(), days=20), post=p_priv)

        # 1ª chamada popula cache base apenas com posts públicos 7d
        snap1 = build_reference_snapshot(now=now, use_cache=True)
        cached_base = cache.get(SNAPSHOT_CACHE_KEY)
        assert cached_base is not None
        assert p_public.id in cached_base.counts_by_post
        assert p_old.id not in cached_base.counts_by_post
        assert p_priv.id not in cached_base.counts_by_post
        assert snap1.mu_save == cached_base.mu_save

        # 2ª chamada com extra_posts: espiona _collect_signal_counts
        with patch(
            "core.services.feed_stats._collect_signal_counts",
            wraps=feed_stats._collect_signal_counts,
        ) as spy_collect:
            snap2 = build_reference_snapshot(
                extra_posts=[p_public, p_old, p_priv],
                now=now,
                use_cache=True,
            )

        assert spy_collect.call_count == 1
        called_ids = list(spy_collect.call_args.args[0])
        assert set(called_ids) == {p_old.id, p_priv.id}
        assert p_public.id not in called_ids

        # Sinais reais foram computados (não assumiu 0)
        assert snap2.counts_by_post[p_old.id].saves == 2
        assert snap2.counts_by_post[p_old.id].likes == 1
        assert snap2.counts_by_post[p_priv.id].likes == 1
        assert snap2.mu_save == cached_base.mu_save
        assert snap2.sorted_save_rates == cached_base.sorted_save_rates

        # Cache global compartilhado não foi contaminado por extra_posts privados/antigos
        cached_after = cache.get(SNAPSHOT_CACHE_KEY)
        assert p_priv.id not in cached_after.counts_by_post
        assert p_old.id not in cached_after.counts_by_post

        # 3ª chamada sem missing_ids não invoca _collect_signal_counts
        with patch(
            "core.services.feed_stats._collect_signal_counts",
            wraps=feed_stats._collect_signal_counts,
        ) as spy_hit:
            snap3 = build_reference_snapshot(extra_posts=[p_public], now=now, use_cache=True)
        assert spy_hit.call_count == 0
        assert p_public.id in snap3.counts_by_post

    def test_snapshot_cache_bypass_quando_posts_explicito_ou_use_cache_false(self):
        now = timezone.now()
        author = _age_user(UserFactory(), days=30)
        p1 = PostFactory(author=author, visibility=Post.Visibility.PUBLIC)

        # use_cache=False (default) nunca lê nem grava cache
        build_reference_snapshot(now=now, use_cache=False)
        assert cache.get(SNAPSHOT_CACHE_KEY) is None

        # posts explícito faz bypass mesmo com use_cache=True
        build_reference_snapshot(posts=[p1], now=now, use_cache=True)
        assert cache.get(SNAPSHOT_CACHE_KEY) is None

    def test_rank_for_you_respeita_pool_limit_e_teto_100(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=60)
        # 55 autores x 2 posts = 110 posts públicos elegíveis (respeita AUTHOR_PAGE_CAP=2)
        for _ in range(55):
            author = _age_user(UserFactory(), days=40)
            PostFactory(author=author, visibility=Post.Visibility.PUBLIC)
            PostFactory(author=author, visibility=Post.Visibility.PUBLIC)

        res_15 = rank_for_you_detailed(user=viewer, limit=5, pool_limit=15, now=now)
        assert len(res_15.items) == 15

        res_capped = rank_for_you_detailed(user=viewer, limit=20, pool_limit=150, now=now)
        assert len(res_capped.items) == FOR_YOU_SESSION_POOL_SIZE
        assert len(res_capped.items) == 100

    @override_settings(
        FEED_HIDE_RATE_LIMIT=0.05,
        FEED_REPORT_RATE_LIMIT=0.02,
        FEED_TRUSTED_ACCOUNT_MIN_AGE_DAYS=7,
    )
    def test_supressao_extrema_suprime_out_of_network_mas_preserva_in_network(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=60)
        in_author = _age_user(UserFactory(), days=60)
        out_extreme_author = _age_user(UserFactory(), days=60)
        out_clean_author = _age_user(UserFactory(), days=60)

        FollowFactory(follower=viewer, followed=in_author)

        p_in_extreme = PostFactory(author=in_author, visibility=Post.Visibility.PUBLIC)
        p_out_extreme = PostFactory(author=out_extreme_author, visibility=Post.Visibility.PUBLIC)
        p_out_clean = PostFactory(author=out_clean_author, visibility=Post.Visibility.PUBLIC)

        for target_post in (p_in_extreme, p_out_extreme):
            for _ in range(6):
                actor = _age_user(UserFactory(), days=30)
                FeedFeedbackFactory(
                    user=actor,
                    post=target_post,
                    feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
                )
                Report.objects.create(
                    reporter=actor,
                    target_type=Report.TargetType.POST,
                    target_id=str(target_post.id),
                    reason=Report.Reason.SPAM,
                )

        res = rank_for_you_detailed(user=viewer, limit=20, now=now)
        returned_ids = {item.post_id for item in res.items}

        assert res.breakdowns[p_out_extreme.id].hide_norm >= 1.0
        assert res.breakdowns[p_out_extreme.id].report_norm >= 1.0
        assert p_out_extreme.id not in returned_ids
        assert p_in_extreme.id in returned_ids
        assert p_out_clean.id in returned_ids

    @override_settings(
        FEED_HIDE_RATE_LIMIT=0.03,
        FEED_REPORT_RATE_LIMIT=0.02,
        FEED_TRUSTED_ACCOUNT_MIN_AGE_DAYS=7,
        FEED_MIN_SUPPRESSION_SIGNALS=6,
    )
    def test_supressao_extrema_exige_minimo_de_sinais_maduros_contra_brigading_pequeno(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=60)
        artist = _age_user(UserFactory(), days=60)
        p_artist = PostFactory(author=artist, visibility=Post.Visibility.PUBLIC)

        for _ in range(4):
            brig = _age_user(UserFactory(), days=30)
            FeedFeedbackFactory(
                user=brig,
                post=p_artist,
                feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
            )
            Report.objects.create(
                reporter=brig,
                target_type=Report.TargetType.POST,
                target_id=str(p_artist.id),
                reason=Report.Reason.SPAM,
            )

        res = rank_for_you_detailed(user=viewer, limit=20, now=now)
        assert res.breakdowns[p_artist.id].hide_norm >= 1.0
        assert res.breakdowns[p_artist.id].report_norm >= 1.0
        assert p_artist.id in {item.post_id for item in res.items}


# =============================================================================
# 2. R3 — Cliente Rust (feed_client.py), Circuit Breaker 60s e Fallback
# =============================================================================


@pytest.mark.django_db
class TestR3RustClientAndCircuitBreaker:
    @override_settings(FEED_SERVICE_URL="http://feed.local:3000")
    def test_skip_http_quando_feature_flag_desabilitada(self):
        user = UserFactory()
        _enable_rust_flag(enabled=False)

        with patch("core.services.feed_client.requests.post") as mock_post:
            res = fetch_for_you_from_rust(user=user, candidates=[], limit=20)

        assert res is None
        mock_post.assert_not_called()

    @override_settings(FEED_SERVICE_URL="")
    def test_skip_http_quando_feed_service_url_vazia(self):
        user = UserFactory()
        _enable_rust_flag(enabled=True)

        with patch("core.services.feed_client.requests.post") as mock_post:
            res = fetch_for_you_from_rust(user=user, candidates=[], limit=20)

        assert res is None
        mock_post.assert_not_called()

    @override_settings(FEED_SERVICE_URL="http://feed.local:3000")
    def test_valida_json_contrato_e_retorna_itens(self):
        user = UserFactory()
        _enable_rust_flag(enabled=True)
        post = PostFactory()

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "items": [
                {
                    "post_id": str(post.id),
                    "reason": "hashtag_affinity",
                    "explanation": "python",
                }
            ],
            "next_cursor": None,
        }

        with patch("core.services.feed_client.requests.post", return_value=mock_resp) as mock_post:
            res = fetch_for_you_from_rust(user=user, candidates=[post], limit=50)

        assert res == [
            {
                "post_id": str(post.id),
                "reason": "hashtag_affinity",
                "explanation": "python",
            }
        ]
        mock_post.assert_called_once()
        _, kwargs = mock_post.call_args
        assert kwargs["timeout"] == FEED_SERVICE_TIMEOUT_SECONDS
        assert cache.get(FEED_SERVICE_CB_KEY) is None

    @override_settings(FEED_SERVICE_URL="http://feed.local:3000")
    @pytest.mark.parametrize(
        "failure_mode",
        ["timeout", "status_503", "invalid_schema"],
    )
    def test_abre_circuit_breaker_60s_em_falhas_e_pula_chamada_subsequente(self, failure_mode):
        user = UserFactory()
        _enable_rust_flag(enabled=True)
        post = PostFactory()

        def _fake_post(*args, **kwargs):
            if failure_mode == "timeout":
                raise requests.Timeout("timed out")
            resp = MagicMock()
            if failure_mode == "status_503":
                resp.status_code = 503
                resp.json.return_value = {"detail": "unavailable"}
            else:
                resp.status_code = 200
                resp.json.return_value = {
                    "items": [{"post_id": "invalid-uuid", "reason": "unknown", "extra": 1}],
                    "next_cursor": None,
                }
            return resp

        with patch("core.services.feed_client.cache.set", wraps=cache.set) as spy_cache_set:
            with patch(
                "core.services.feed_client.requests.post", side_effect=_fake_post
            ) as mock_post:
                res1 = fetch_for_you_from_rust(user=user, candidates=[post], limit=20)
                res2 = fetch_for_you_from_rust(user=user, candidates=[post], limit=20)

        assert res1 is None
        assert res2 is None
        assert mock_post.call_count == 1
        assert bool(cache.get(FEED_SERVICE_CB_KEY)) is True
        cb_set_calls = [c for c in spy_cache_set.call_args_list if c.args[0] == FEED_SERVICE_CB_KEY]
        assert len(cb_set_calls) == 1
        assert cb_set_calls[0].args[2] == FEED_SERVICE_CB_TTL_SECONDS

    @override_settings(FEED_SERVICE_URL="http://feed.local:3000")
    def test_orquestracao_filtra_visibilidade_e_hide_mesmo_quando_rust_retorna_posts_proibidos(
        self,
    ):
        viewer = _age_user(UserFactory(), days=40)
        _enable_rust_flag(enabled=True)

        ok_author = _age_user(UserFactory(), days=40)
        priv_author = _age_user(UserFactory(), days=40)
        _make_private(priv_author)
        blocked_author = _age_user(UserFactory(), days=40)
        muted_author = _age_user(UserFactory(), days=40)

        BlockFactory(blocker=viewer, blocked=blocked_author)
        Mute.objects.create(muter=viewer, muted=muted_author)

        p_ok = PostFactory(author=ok_author, visibility=Post.Visibility.PUBLIC)
        p_priv = PostFactory(author=priv_author, visibility=Post.Visibility.PUBLIC)
        p_blocked = PostFactory(author=blocked_author, visibility=Post.Visibility.PUBLIC)
        p_muted = PostFactory(author=muted_author, visibility=Post.Visibility.PUBLIC)
        p_hidden = PostFactory(author=ok_author, visibility=Post.Visibility.PUBLIC)
        FeedFeedbackFactory(
            user=viewer,
            post=p_hidden,
            feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
        )

        rust_payload = {
            "items": [
                {"post_id": str(p_priv.id), "reason": "recommended"},
                {"post_id": str(p_blocked.id), "reason": "recommended"},
                {"post_id": str(p_muted.id), "reason": "recommended"},
                {"post_id": str(p_hidden.id), "reason": "recommended"},
                {"post_id": str(p_ok.id), "reason": "recommended", "explanation": None},
            ],
            "next_cursor": None,
        }
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = rust_payload

        client = auth_client(viewer)
        with patch("core.services.feed.random.random", return_value=0.99):
            with patch("core.services.feed_client.requests.post", return_value=mock_resp):
                resp = client.get("/api/feed/for-you/")

        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()
        jsonschema.validate(instance=data, schema=_load_feed_schema())
        ids = [item["post_id"] for item in data["items"]]
        assert ids == [str(p_ok.id)]

    @override_settings(FEED_SERVICE_URL="http://feed.local:3000")
    def test_orquestracao_faz_fallback_transparente_para_python_quando_rust_falha(self):
        viewer = _age_user(UserFactory(), days=40)
        author = _age_user(UserFactory(), days=40)
        p_pub = PostFactory(author=author, visibility=Post.Visibility.PUBLIC)
        _enable_rust_flag(enabled=True)

        client = auth_client(viewer)
        with patch("core.services.feed.random.random", return_value=0.99):
            with patch(
                "core.services.feed_client.requests.post",
                side_effect=requests.Timeout("timeout"),
            ):
                resp = client.get("/api/feed/for-you/")

        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()
        jsonschema.validate(instance=data, schema=_load_feed_schema())
        assert [item["post_id"] for item in data["items"]] == [str(p_pub.id)]
        assert bool(cache.get(FEED_SERVICE_CB_KEY)) is True

    @override_settings(FEED_SERVICE_URL="http://feed.local:3000")
    def test_serializa_candidatos_e_fallback_de_schema_em_oserror(self):
        post = PostFactory()
        now = timezone.now()
        pid = uuid.uuid4()

        dict_cand = feed_client._serialize_candidate(
            {"post_id": pid, "created_at": now, "score_hint": 1.5}
        )
        assert dict_cand == {
            "post_id": str(pid),
            "created_at": now.isoformat(),
            "score_hint": 1.5,
        }

        obj_cand = feed_client._serialize_candidate(post)
        assert obj_cand["post_id"] == str(post.id)
        assert obj_cand["author_id"] == str(post.author_id)
        assert obj_cand["created_at"] is not None

        raw_cand = feed_client._serialize_candidate("plain-id")
        assert raw_cand == {"post_id": "plain-id"}

        prev_cache = feed_client._CACHED_FEED_SCHEMA
        try:
            feed_client._CACHED_FEED_SCHEMA = None
            with patch("pathlib.Path.read_text", side_effect=OSError("io fail")):
                fallback = feed_client._get_feed_contract_schema()
            assert fallback is feed_client._FALLBACK_FEED_CONTRACT_SCHEMA
        finally:
            feed_client._CACHED_FEED_SCHEMA = prev_cache

        user = UserFactory()
        _enable_rust_flag(enabled=True)
        with patch(
            "core.services.feed_client.requests.post",
            side_effect=requests.ConnectionError("conn refused"),
        ):
            assert (
                fetch_for_you_from_rust(user=user, candidates=[{"post_id": pid}], limit=10) is None
            )
        assert bool(cache.get(FEED_SERVICE_CB_KEY)) is True


# =============================================================================
# 3. GET /api/feed/for-you/ — Contrato, Paginação, Isolamento R5, Invalidação
# =============================================================================


@pytest.mark.django_db
class TestForYouFeedEndpoint:
    def test_unauthenticated_retorna_401_ou_403(self):
        resp = APIClient().get("/api/feed/for-you/")
        assert resp.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    def test_resposta_valida_contra_json_schema_sem_campos_extras(self):
        viewer = _age_user(UserFactory(), days=40)
        followed = _age_user(UserFactory(), days=40)
        FollowFactory(follower=viewer, followed=followed)
        PostFactory(author=followed)

        out_author = _age_user(UserFactory(), days=40)
        p_tag = PostFactory(author=out_author)
        _attach_tags(p_tag, "musica")
        viewer.profile.preferred_hashtags = ["musica"]
        viewer.profile.save(update_fields=["preferred_hashtags"])

        client = auth_client(viewer)
        with patch("core.services.feed.random.random", return_value=0.99):
            resp = client.get("/api/feed/for-you/")

        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()
        jsonschema.validate(
            instance=data,
            schema=_load_feed_schema(),
            format_checker=jsonschema.FormatChecker(),
        )
        assert "is_control" not in data
        assert "weights_version" not in data
        for item in data["items"]:
            assert "is_control" not in item
            assert set(item.keys()) <= {"post_id", "reason", "cursor", "explanation"}

    def test_paginacao_por_cursor_disjunta_sem_repetir_post_id(self):
        viewer = _age_user(UserFactory(), days=60)
        created_ids = set()
        for _ in range(7):
            author = _age_user(UserFactory(), days=40)
            created_ids.add(str(PostFactory(author=author, visibility=Post.Visibility.PUBLIC).id))

        client = auth_client(viewer)
        seen_ids: list[str] = []
        cursor = None
        pages = 0

        with patch("core.services.feed.random.random", return_value=0.99):
            while True:
                url = "/api/feed/for-you/?limit=3"
                if cursor:
                    url += f"&cursor={cursor}"
                resp = client.get(url)
                assert resp.status_code == status.HTTP_200_OK
                data = resp.json()
                jsonschema.validate(instance=data, schema=_load_feed_schema())
                page_ids = [item["post_id"] for item in data["items"]]
                seen_ids.extend(page_ids)
                pages += 1
                cursor = data["next_cursor"]
                if cursor is None:
                    break
                assert pages < 10

        assert pages == 3
        assert len(seen_ids) == len(set(seen_ids))
        assert set(seen_ids) == created_ids

    @pytest.mark.parametrize(
        "bad_cursor",
        [
            "bad",
            "not-uuid:0",
            f"{uuid.uuid4()}:-1",
            f"{uuid.uuid4()}:abc",
            f"{uuid.uuid4()}:1:2",
            f"{uuid.uuid4()}:+5",
            f"{uuid.uuid4()}:1_0",
            f"{uuid.uuid4()}:\u0665",
        ],
    )
    def test_cursor_corrompido_retorna_400(self, bad_cursor):
        viewer = UserFactory()
        client = auth_client(viewer)
        resp = client.get("/api/feed/for-you/", {"cursor": bad_cursor})
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.parametrize("bad_limit", ["abc", "+5", "1_0", "\u0665"])
    def test_limit_invalido_nao_inteiro_retorna_400(self, bad_limit):
        viewer = UserFactory()
        client = auth_client(viewer)
        resp = client.get("/api/feed/for-you/", {"limit": bad_limit})
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_isolamento_estrito_de_cursor_entre_usuarios_r5(self):
        user_a = _age_user(UserFactory(), days=60)
        user_b = _age_user(UserFactory(), days=60)

        # Conteúdo privado de círculo exclusivo para A (B não tem acesso)
        friend_a = _age_user(UserFactory(), days=60)
        Follow.objects.create(
            follower=user_a,
            followed=friend_a,
            status=Follow.Status.ACTIVE,
            is_close_friend=True,
        )
        secret_posts = [
            PostFactory(author=friend_a, visibility=Post.Visibility.CIRCLE) for _ in range(4)
        ]
        secret_ids = {str(p.id) for p in secret_posts}

        # Posts públicos extras para paginar
        for _ in range(3):
            pub_author = _age_user(UserFactory(), days=40)
            PostFactory(author=pub_author, visibility=Post.Visibility.PUBLIC)

        client_a = auth_client(user_a)
        client_b = auth_client(user_b)

        with patch("core.services.feed.random.random", return_value=0.99):
            res_a1 = client_a.get("/api/feed/for-you/?limit=2")
            assert res_a1.status_code == status.HTTP_200_OK
            cursor_a = res_a1.json()["next_cursor"]
            assert cursor_a is not None
            sid_a = cursor_a.split(":")[0]

            # Usuário B envia o cursor válido da sessão de A
            res_b = client_b.get(f"/api/feed/for-you/?limit=2&cursor={cursor_a}")
            assert res_b.status_code == status.HTTP_200_OK
            data_b = res_b.json()
            ids_b = {item["post_id"] for item in data_b["items"]}
            assert ids_b.isdisjoint(secret_ids)
            if data_b["next_cursor"]:
                assert data_b["next_cursor"].split(":")[0] != sid_a

            # Sessão de A permanece íntegra e continua paginando sem ter tido offset avançado por B
            res_a2 = client_a.get(f"/api/feed/for-you/?limit=2&cursor={cursor_a}")
            assert res_a2.status_code == status.HTTP_200_OK
            ids_a1 = {item["post_id"] for item in res_a1.json()["items"]}
            ids_a2 = {item["post_id"] for item in res_a2.json()["items"]}
            assert ids_a1.isdisjoint(ids_a2)
            assert len(ids_a2) == 2

    def test_invalidation_cache_em_hide_block_unblock_mute_unmute_e_settings(self):
        viewer = _age_user(UserFactory(), days=60)
        other = _age_user(UserFactory(), days=60)
        PostFactory(author=other, visibility=Post.Visibility.PUBLIC)
        p_hide = PostFactory(author=other, visibility=Post.Visibility.PUBLIC)

        client = auth_client(viewer)
        ver_key = f"feed:foryou:ver:{viewer.id}"

        with patch("core.services.feed.random.random", return_value=0.99):
            resp = client.get("/api/feed/for-you/?limit=1")
            assert resp.status_code == status.HTTP_200_OK

        v0 = int(cache.get(ver_key) or 1)

        # 1. hide_post invalida cache
        r_hide = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "hide_post", "post_id": str(p_hide.id)},
            format="json",
        )
        assert r_hide.status_code == status.HTTP_201_CREATED
        v1 = int(cache.get(ver_key))
        assert v1 > v0

        # 2. block_user e unblock_user invalidam cache do blocker e do target
        other_ver_key = f"feed:foryou:ver:{other.id}"
        invalidate_user_feed_cache(other.id)
        other_v0 = int(cache.get(other_ver_key))

        block_user(blocker=viewer, target_user=other)
        v2 = int(cache.get(ver_key))
        other_v1 = int(cache.get(other_ver_key))
        assert v2 > v1
        assert other_v1 > other_v0

        unblock_user(blocker=viewer, target_user=other)
        v3 = int(cache.get(ver_key))
        other_v2 = int(cache.get(other_ver_key))
        assert v3 > v2
        assert other_v2 > other_v1

        # 3. mute_user e unmute_user invalidam cache do muter
        mute_user(muter=viewer, target_user=other)
        v4 = int(cache.get(ver_key))
        assert v4 > v3

        unmute_user(muter=viewer, target_user=other)
        v5 = int(cache.get(ver_key))
        assert v5 > v4

        # 4. PATCH /api/users/settings/ invalida cache
        r_set = client.patch(
            "/api/users/settings/",
            {"preferred_hashtags": ["#arte"]},
            format="json",
        )
        assert r_set.status_code == status.HTTP_200_OK
        v6 = int(cache.get(ver_key))
        assert v6 > v5

    def test_rechecagem_de_visibilidade_na_leitura_da_segunda_pagina(self):
        viewer = _age_user(UserFactory(), days=60)
        authors = [_age_user(UserFactory(), days=40) for _ in range(7)]
        posts = [PostFactory(author=a, visibility=Post.Visibility.PUBLIC) for a in authors]

        client = auth_client(viewer)
        with patch("core.services.feed.random.random", return_value=0.99):
            page1 = client.get("/api/feed/for-you/?limit=2")
            assert page1.status_code == status.HTTP_200_OK
            cursor = page1.json()["next_cursor"]
            assert cursor is not None
            page1_ids = {item["post_id"] for item in page1.json()["items"]}

            # Posts restantes na sessão cacheada
            remaining = [p for p in posts if str(p.id) not in page1_ids]
            assert len(remaining) == 5
            p_priv, p_blocked, p_muted, p_mod_hidden, p_keep = remaining

            # Altera visibilidade diretamente no banco (sem invalidar versão da sessão)
            _make_private(p_priv.author)
            Block.objects.create(blocker=p_blocked.author, blocked=viewer)
            Mute.objects.create(muter=viewer, muted=p_muted.author)
            Post.objects.filter(pk=p_mod_hidden.pk).update(is_hidden=True)

            page2 = client.get(f"/api/feed/for-you/?limit=5&cursor={cursor}")
            assert page2.status_code == status.HTTP_200_OK
            page2_ids = {item["post_id"] for item in page2.json()["items"]}

        for forbidden in (p_priv, p_blocked, p_muted, p_mod_hidden):
            assert str(forbidden.id) not in page2_ids
        assert str(p_keep.id) in page2_ids

    def test_fatia_de_controle_entrega_cronologico_sem_expor_is_control(self):
        viewer = _age_user(UserFactory(), days=60)
        a1 = _age_user(UserFactory(), days=40)
        a2 = _age_user(UserFactory(), days=40)
        p1 = PostFactory(author=a1, visibility=Post.Visibility.PUBLIC)
        p2 = PostFactory(author=a2, visibility=Post.Visibility.PUBLIC)

        client = auth_client(viewer)
        with (
            patch("core.services.feed.random.random", return_value=0.01),
            patch("core.services.feed.rank_for_you_detailed") as spy_ranker,
            patch("core.services.feed.fetch_for_you_from_rust") as spy_rust,
        ):
            resp = client.get("/api/feed/for-you/")

        assert resp.status_code == status.HTTP_200_OK
        spy_ranker.assert_not_called()
        spy_rust.assert_not_called()

        data = resp.json()
        jsonschema.validate(instance=data, schema=_load_feed_schema())
        assert "is_control" not in data
        assert [item["post_id"] for item in data["items"]] == [str(p2.id), str(p1.id)]
        assert all(
            item["reason"] == "explore" and "is_control" not in item for item in data["items"]
        )

    def test_opt_out_d1_cronologico_nao_chama_ranker_nem_rust_e_pagina_com_cursor(self):
        viewer = _age_user(UserFactory(), days=60)
        viewer.profile.algorithmic_feed_enabled = False
        viewer.profile.save(update_fields=["algorithmic_feed_enabled"])

        ok_author = _age_user(UserFactory(), days=40)
        priv_author = _age_user(UserFactory(), days=40)
        _make_private(priv_author)
        blocked_author = _age_user(UserFactory(), days=40)
        muted_author = _age_user(UserFactory(), days=40)

        BlockFactory(blocker=viewer, blocked=blocked_author)
        Mute.objects.create(muter=viewer, muted=muted_author)

        p1 = PostFactory(author=ok_author, visibility=Post.Visibility.PUBLIC)
        p2 = PostFactory(author=ok_author, visibility=Post.Visibility.PUBLIC)
        p3 = PostFactory(author=ok_author, visibility=Post.Visibility.PUBLIC)
        p_hidden = PostFactory(author=ok_author, visibility=Post.Visibility.PUBLIC)
        p_priv = PostFactory(author=priv_author, visibility=Post.Visibility.PUBLIC)
        p_blocked = PostFactory(author=blocked_author, visibility=Post.Visibility.PUBLIC)
        p_muted = PostFactory(author=muted_author, visibility=Post.Visibility.PUBLIC)

        FeedFeedbackFactory(
            user=viewer,
            post=p_hidden,
            feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
        )

        client = auth_client(viewer)
        with (
            patch("core.services.feed.rank_for_you_detailed") as spy_ranker,
            patch("core.services.feed.fetch_for_you_from_rust") as spy_rust,
        ):
            r1 = client.get("/api/feed/for-you/?limit=2")
            assert r1.status_code == status.HTTP_200_OK
            d1 = r1.json()
            jsonschema.validate(instance=d1, schema=_load_feed_schema())
            assert [i["post_id"] for i in d1["items"]] == [str(p3.id), str(p2.id)]
            assert d1["next_cursor"] == str(p2.id)

            r2 = client.get(f"/api/feed/for-you/?limit=2&cursor={d1['next_cursor']}")
            assert r2.status_code == status.HTTP_200_OK
            d2 = r2.json()
            jsonschema.validate(instance=d2, schema=_load_feed_schema())
            assert [i["post_id"] for i in d2["items"]] == [str(p1.id)]
            assert d2["next_cursor"] is None

            r_bad = client.get("/api/feed/for-you/?cursor=not-a-uuid")
            assert r_bad.status_code == status.HTTP_400_BAD_REQUEST

        spy_ranker.assert_not_called()
        spy_rust.assert_not_called()

        all_returned = {i["post_id"] for i in d1["items"] + d2["items"]}
        for forbidden in (p_hidden, p_priv, p_blocked, p_muted):
            assert str(forbidden.id) not in all_returned

    def test_get_for_you_feed_direto_isola_sessao(self):
        user = _age_user(UserFactory(), days=40)
        author = _age_user(UserFactory(), days=40)
        PostFactory(author=author, visibility=Post.Visibility.PUBLIC)

        with patch("core.services.feed.random.random", return_value=0.99):
            res = get_for_you_feed(user=user, limit=10)
        assert len(res["items"]) == 1


# =============================================================================
# 4. /api/feed/feedback/ & /api/feed/feedback/<uuid:pk>/
# =============================================================================


@pytest.mark.django_db
class TestFeedFeedbackEndpoints:
    def test_unauthenticated_retorna_401_ou_403(self):
        anon = APIClient()
        assert anon.get("/api/feed/feedback/").status_code in (401, 403)
        assert anon.post("/api/feed/feedback/", {}, format="json").status_code in (401, 403)
        assert anon.delete(f"/api/feed/feedback/{uuid.uuid4()}/").status_code in (401, 403)

    def test_cria_tipos_feedback_normaliza_tag_e_garante_idempotencia(self):
        viewer = UserFactory()
        author = UserFactory()
        author2 = UserFactory()
        post1 = PostFactory(author=author, visibility=Post.Visibility.PUBLIC)
        post2 = PostFactory(author=author, visibility=Post.Visibility.PUBLIC)
        client = auth_client(viewer)

        # hide_post via post_id (201) + duplicado idempotente (200)
        r1 = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "hide_post", "post_id": str(post1.id)},
            format="json",
        )
        assert r1.status_code == status.HTTP_201_CREATED
        assert r1.json()["value"] == str(post1.id)
        assert r1.json()["post_id"] == str(post1.id)

        r1_dup = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "hide_post", "post_id": str(post1.id)},
            format="json",
        )
        assert r1_dup.status_code == status.HTTP_200_OK
        assert r1_dup.json()["id"] == r1.json()["id"]

        # hide_post via value UUID
        r_hide_val = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "hide_post", "value": str(post2.id)},
            format="json",
        )
        assert r_hide_val.status_code == status.HTTP_201_CREATED
        assert r_hide_val.json()["value"] == str(post2.id)

        # less_author via post_id
        r_la_post = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "less_author", "post_id": str(post1.id)},
            format="json",
        )
        assert r_la_post.status_code == status.HTTP_201_CREATED
        assert r_la_post.json()["value"] == str(author.id)

        # less_author via value (UUID do autor)
        r_la_val = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "less_author", "value": str(author2.id)},
            format="json",
        )
        assert r_la_val.status_code == status.HTTP_201_CREATED
        assert r_la_val.json()["value"] == str(author2.id)
        assert r_la_val.json()["post_id"] is None

        # more_hashtag com normalização #Tag
        r_tag = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "more_hashtag", "value": "  #Python  "},
            format="json",
        )
        assert r_tag.status_code == status.HTTP_201_CREATED
        assert r_tag.json()["value"] == "python"

    def test_remocao_atomica_de_sinal_oposto_sem_afetar_outro_usuario(self):
        user_a = UserFactory()
        user_b = UserFactory()
        client_a = auth_client(user_a)
        client_b = auth_client(user_b)

        # Ambos criam less_hashtag para "rust"
        assert (
            client_a.post(
                "/api/feed/feedback/",
                {"feedback_type": "less_hashtag", "value": "#Rust"},
                format="json",
            ).status_code
            == status.HTTP_201_CREATED
        )
        assert (
            client_b.post(
                "/api/feed/feedback/",
                {"feedback_type": "less_hashtag", "value": "rust"},
                format="json",
            ).status_code
            == status.HTTP_201_CREATED
        )

        # user_a muda para more_hashtag -> remove less_hashtag de user_a, mantém o de user_b
        r_more = client_a.post(
            "/api/feed/feedback/",
            {"feedback_type": "more_hashtag", "value": "  #RUST "},
            format="json",
        )
        assert r_more.status_code == status.HTTP_201_CREATED
        assert not FeedFeedback.objects.filter(
            user=user_a, feedback_type=FeedFeedback.FeedbackType.LESS_HASHTAG, value="rust"
        ).exists()
        assert FeedFeedback.objects.filter(
            user=user_a, feedback_type=FeedFeedback.FeedbackType.MORE_HASHTAG, value="rust"
        ).exists()
        assert FeedFeedback.objects.filter(
            user=user_b, feedback_type=FeedFeedback.FeedbackType.LESS_HASHTAG, value="rust"
        ).exists()

        # Inverso: user_a cria less_hashtag -> remove more_hashtag de user_a
        r_less = client_a.post(
            "/api/feed/feedback/",
            {"feedback_type": "less_hashtag", "value": "rust"},
            format="json",
        )
        assert r_less.status_code == status.HTTP_201_CREATED
        assert not FeedFeedback.objects.filter(
            user=user_a, feedback_type=FeedFeedback.FeedbackType.MORE_HASHTAG, value="rust"
        ).exists()

    def test_rejeita_posts_e_autores_inexistentes_privados_bloqueados_silenciados_400(self):
        viewer = UserFactory()
        priv_author = UserFactory()
        _make_private(priv_author)
        blocked_author = UserFactory()
        muted_author = UserFactory()

        BlockFactory(blocker=blocked_author, blocked=viewer)
        Mute.objects.create(muter=viewer, muted=muted_author)

        p_priv = PostFactory(author=priv_author, visibility=Post.Visibility.PUBLIC)
        p_blocked = PostFactory(author=blocked_author, visibility=Post.Visibility.PUBLIC)
        p_muted = PostFactory(author=muted_author, visibility=Post.Visibility.PUBLIC)

        client = auth_client(viewer)
        responses = [
            client.post(
                "/api/feed/feedback/",
                {"feedback_type": "hide_post", "post_id": str(uuid.uuid4())},
                format="json",
            ),
            client.post(
                "/api/feed/feedback/",
                {"feedback_type": "hide_post", "post_id": str(p_priv.id)},
                format="json",
            ),
            client.post(
                "/api/feed/feedback/",
                {"feedback_type": "hide_post", "post_id": str(p_blocked.id)},
                format="json",
            ),
            client.post(
                "/api/feed/feedback/",
                {"feedback_type": "hide_post", "post_id": str(p_muted.id)},
                format="json",
            ),
            client.post(
                "/api/feed/feedback/",
                {"feedback_type": "less_author", "value": str(uuid.uuid4())},
                format="json",
            ),
            client.post(
                "/api/feed/feedback/",
                {"feedback_type": "less_author", "value": str(blocked_author.id)},
                format="json",
            ),
            client.post(
                "/api/feed/feedback/",
                {"feedback_type": "more_hashtag", "value": "tag com espaco"},
                format="json",
            ),
            client.post(
                "/api/feed/feedback/",
                {"feedback_type": "more_hashtag", "value": "   #  "},
                format="json",
            ),
        ]
        for resp in responses:
            assert resp.status_code == status.HTTP_400_BAD_REQUEST

        # Mensagem genérica anti-enumeração para posts inexistentes vs privados vs bloqueados
        detail_nonexistent = responses[0].json()
        detail_private = responses[1].json()
        detail_blocked = responses[2].json()
        assert detail_nonexistent == detail_private == detail_blocked

    def test_get_lista_apenas_proprios_e_delete_bloqueia_idor_r5(self):
        user_a = UserFactory()
        user_b = UserFactory()
        post = PostFactory()

        fb_a = FeedFeedbackFactory(user=user_a, post=post)
        fb_b = FeedFeedbackFactory(user=user_b, post=post)

        client_a = auth_client(user_a)
        res_list = client_a.get("/api/feed/feedback/")
        assert res_list.status_code == status.HTTP_200_OK
        listed_ids = {item["id"] for item in res_list.json()["items"]}
        assert listed_ids == {str(fb_a.id)}
        assert str(fb_b.id) not in listed_ids

        # IDOR: user_a tentando deletar feedback de user_b -> 404 (nunca 403)
        res_idor = client_a.delete(f"/api/feed/feedback/{fb_b.id}/")
        assert res_idor.status_code == status.HTTP_404_NOT_FOUND
        assert FeedFeedback.objects.filter(pk=fb_b.id).exists()

        # Deletar o próprio -> 204 e invalida cache do feed
        ver_key = f"feed:foryou:ver:{user_a.id}"
        invalidate_user_feed_cache(user_a.id)
        v_before = int(cache.get(ver_key))

        res_del = client_a.delete(f"/api/feed/feedback/{fb_a.id}/")
        assert res_del.status_code == status.HTTP_204_NO_CONTENT
        assert not FeedFeedback.objects.filter(pk=fb_a.id).exists()
        assert int(cache.get(ver_key)) > v_before

    def test_regressao_normalize_hashtag_multiplos_hashes_record_feed_feedback_atomico_e_idempotente(
        self,
    ):
        u = UserFactory()
        fb1, created1 = record_feed_feedback(
            user=u,
            feedback_type="more_hashtag",
            value="#directbug",
        )
        assert created1 is True
        assert fb1.value == "directbug"

        fb2, created2 = record_feed_feedback(
            user=u,
            feedback_type="less_hashtag",
            value="# #directbug",
        )
        assert created2 is True
        assert fb2.value == "directbug"
        assert fb2.feedback_type == FeedFeedback.FeedbackType.LESS_HASHTAG

        rows = list(FeedFeedback.objects.filter(user=u, value="directbug"))
        assert len(rows) == 1
        assert rows[0].id == fb2.id

        fb3, created3 = record_feed_feedback(
            user=u,
            feedback_type="less_hashtag",
            value="# #directbug",
        )
        assert created3 is False
        assert fb3.id == fb2.id

    def test_validacao_serializer_hide_post_e_less_author_edge_cases(self):
        viewer = UserFactory()
        author = UserFactory()
        post = PostFactory(author=author, visibility=Post.Visibility.PUBLIC)
        client = auth_client(viewer)

        # hide_post sem post_id e sem value -> 400
        r_hide_empty = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "hide_post"},
            format="json",
        )
        assert r_hide_empty.status_code == status.HTTP_400_BAD_REQUEST

        # hide_post sem post_id e value UUID inválido -> 400
        r_hide_bad = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "hide_post", "value": "not-a-uuid"},
            format="json",
        )
        assert r_hide_bad.status_code == status.HTTP_400_BAD_REQUEST

        # less_author sem post_id e sem value -> 400
        r_less_empty = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "less_author"},
            format="json",
        )
        assert r_less_empty.status_code == status.HTTP_400_BAD_REQUEST

        # less_author sem post_id e value inválido -> 400
        r_less_bad = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "less_author", "value": "not-a-uuid"},
            format="json",
        )
        assert r_less_bad.status_code == status.HTTP_400_BAD_REQUEST

        # less_author com post_id válido e value inválido -> 400
        r_less_mixed = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "less_author", "post_id": str(post.id), "value": "not-a-uuid"},
            format="json",
        )
        assert r_less_mixed.status_code == status.HTTP_400_BAD_REQUEST

        # hide_post passando UUID válido via value (sem post_id explícito) -> 201
        r_hide_via_val = client.post(
            "/api/feed/feedback/",
            {"feedback_type": "hide_post", "value": str(post.id)},
            format="json",
        )
        assert r_hide_via_val.status_code == status.HTTP_201_CREATED
        assert r_hide_via_val.json()["post_id"] == str(post.id)


# =============================================================================
# 5. POST /api/feed/impressions/
# =============================================================================


@pytest.mark.django_db
class TestFeedImpressionsEndpoint:
    def test_unauthenticated_retorna_401_ou_403(self):
        resp = APIClient().post("/api/feed/impressions/", {"items": []}, format="json")
        assert resp.status_code in (401, 403)

    def test_lote_valido_grava_com_weights_version_e_retorna_201(self):
        viewer = UserFactory()
        p1 = PostFactory(visibility=Post.Visibility.PUBLIC)
        p2 = PostFactory(visibility=Post.Visibility.PUBLIC)
        client = auth_client(viewer)

        resp = client.post(
            "/api/feed/impressions/",
            {
                "items": [
                    {
                        "post_id": str(p1.id),
                        "source": "for_you",
                        "reason": "recommended",
                        "position": 0,
                        "qualified": True,
                        "is_control": False,
                    },
                    {
                        "post_id": str(p2.id),
                        "source": "following",
                        "reason": "following",
                        "position": 1,
                        "qualified": False,
                    },
                ]
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert resp.json() == {"recorded": 2}

        imps = list(PostImpression.objects.filter(user=viewer).order_by("position"))
        assert len(imps) == 2
        assert all(imp.weights_version == FEED_WEIGHTS_VERSION for imp in imps)
        assert imps[0].post_id == p1.id
        assert imps[1].post_id == p2.id
        assert imps[1].qualified is False

    def test_rejeita_lote_vazio_ou_maior_que_50_com_400(self):
        viewer = UserFactory()
        post = PostFactory()
        client = auth_client(viewer)

        r_empty = client.post("/api/feed/impressions/", {"items": []}, format="json")
        assert r_empty.status_code == status.HTTP_400_BAD_REQUEST

        oversized = [
            {"post_id": str(post.id), "position": i} for i in range(MAX_IMPRESSIONS_BATCH + 1)
        ]
        r_over = client.post("/api/feed/impressions/", {"items": oversized}, format="json")
        assert r_over.status_code == status.HTTP_400_BAD_REQUEST
        assert PostImpression.objects.filter(user=viewer).count() == 0

    def test_ignora_silenciosamente_posts_privados_bloqueados_silenciados_inexistentes(self):
        viewer = UserFactory()
        ok_post = PostFactory(visibility=Post.Visibility.PUBLIC)
        priv_author = UserFactory()
        _make_private(priv_author)
        p_priv = PostFactory(author=priv_author, visibility=Post.Visibility.PUBLIC)
        blocked_author = UserFactory()
        BlockFactory(blocker=blocked_author, blocked=viewer)
        p_blocked = PostFactory(author=blocked_author, visibility=Post.Visibility.PUBLIC)
        muted_author = UserFactory()
        Mute.objects.create(muter=viewer, muted=muted_author)
        p_muted = PostFactory(author=muted_author, visibility=Post.Visibility.PUBLIC)

        client = auth_client(viewer)
        resp = client.post(
            "/api/feed/impressions/",
            {
                "items": [
                    {"post_id": str(ok_post.id), "position": 0},
                    {"post_id": str(p_priv.id), "position": 1},
                    {"post_id": str(p_blocked.id), "position": 2},
                    {"post_id": str(p_muted.id), "position": 3},
                    {"post_id": str(uuid.uuid4()), "position": 4},
                ]
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert resp.json() == {"recorded": 1}
        recorded_ids = list(
            PostImpression.objects.filter(user=viewer).values_list("post_id", flat=True)
        )
        assert recorded_ids == [ok_post.id]

    def test_opt_out_lgpd_nao_grava_impressoes(self):
        viewer = UserFactory()
        viewer.profile.algorithmic_feed_enabled = False
        viewer.profile.save(update_fields=["algorithmic_feed_enabled"])
        post = PostFactory(visibility=Post.Visibility.PUBLIC)

        client = auth_client(viewer)
        resp = client.post(
            "/api/feed/impressions/",
            {"items": [{"post_id": str(post.id), "position": 0}]},
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert resp.json() == {"recorded": 0}
        assert PostImpression.objects.filter(user=viewer).count() == 0

    def test_deduplica_post_id_repetido_no_mesmo_lote(self):
        viewer = UserFactory()
        p1 = PostFactory(visibility=Post.Visibility.PUBLIC)
        p2 = PostFactory(visibility=Post.Visibility.PUBLIC)
        client = auth_client(viewer)

        resp = client.post(
            "/api/feed/impressions/",
            {
                "items": [
                    {"post_id": str(p1.id), "position": 0},
                    {"post_id": str(p1.id), "position": 1},
                    {"post_id": str(p1.id), "position": 2},
                    {"post_id": str(p2.id), "position": 3},
                ]
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert resp.json() == {"recorded": 2}
        assert PostImpression.objects.filter(user=viewer).count() == 2
        assert set(
            PostImpression.objects.filter(user=viewer).values_list("post_id", flat=True)
        ) == {p1.id, p2.id}

    def test_ignora_is_control_forjado_e_aplica_is_control_da_sessao_servidor(self):
        viewer = _age_user(UserFactory(), days=40)
        author = _age_user(UserFactory(), days=40)
        p_ctrl = PostFactory(author=author, visibility=Post.Visibility.PUBLIC)
        client = auth_client(viewer)

        # 1) Cliente tentando forjar is_control=True sem estar em sessão controle -> gravado False
        resp_spoof = client.post(
            "/api/feed/impressions/",
            {
                "items": [
                    {
                        "post_id": str(p_ctrl.id),
                        "source": "for_you",
                        "position": 0,
                        "is_control": True,
                    }
                ]
            },
            format="json",
        )
        assert resp_spoof.status_code == status.HTTP_201_CREATED
        assert PostImpression.objects.get(user=viewer, post=p_ctrl).is_control is False

        # 2) Servidor entra na fatia controle 2% -> impressão for_you grava is_control=True
        PostImpression.objects.filter(user=viewer).delete()
        with patch("core.services.feed.random.random", return_value=0.0):
            resp_feed = client.get("/api/feed/for-you/")
        assert resp_feed.status_code == status.HTTP_200_OK
        assert any(item["post_id"] == str(p_ctrl.id) for item in resp_feed.json()["items"])

        resp_ctrl = client.post(
            "/api/feed/impressions/",
            {
                "items": [
                    {
                        "post_id": str(p_ctrl.id),
                        "source": "for_you",
                        "position": 0,
                        "is_control": False,
                    }
                ]
            },
            format="json",
        )
        assert resp_ctrl.status_code == status.HTTP_201_CREATED
        assert PostImpression.objects.get(user=viewer, post=p_ctrl).is_control is True

        # 3) Source diferente de for_you ou cache invalidado -> volta a False mesmo com spoof True
        PostImpression.objects.filter(user=viewer).delete()
        resp_following = client.post(
            "/api/feed/impressions/",
            {
                "items": [
                    {
                        "post_id": str(p_ctrl.id),
                        "source": "following",
                        "position": 0,
                        "is_control": True,
                    }
                ]
            },
            format="json",
        )
        assert resp_following.status_code == status.HTTP_201_CREATED
        assert PostImpression.objects.get(user=viewer, post=p_ctrl).is_control is False

        invalidate_user_feed_cache(viewer.id)
        PostImpression.objects.filter(user=viewer).delete()
        resp_after_inv = client.post(
            "/api/feed/impressions/",
            {
                "items": [
                    {
                        "post_id": str(p_ctrl.id),
                        "source": "for_you",
                        "position": 0,
                        "is_control": True,
                    }
                ]
            },
            format="json",
        )
        assert resp_after_inv.status_code == status.HTTP_201_CREATED
        assert PostImpression.objects.get(user=viewer, post=p_ctrl).is_control is False

    def test_record_feed_impressions_trata_lote_vazio_e_itens_invalidos(self):
        viewer = UserFactory()
        p_ok = PostFactory(visibility=Post.Visibility.PUBLIC)

        assert record_feed_impressions(user=viewer, items=[]) == 0
        assert (
            record_feed_impressions(
                user=viewer,
                items=[{"post_id": "invalid-uuid"}, {"post_id": str(uuid.uuid4())}],
            )
            == 0
        )

        recorded = record_feed_impressions(
            user=viewer,
            items=[
                {"post_id": str(p_ok.id), "source": "invalid_source", "position": "bad-int"},
            ],
        )
        assert recorded == 1
        imp = PostImpression.objects.get(user=viewer, post=p_ok)
        assert imp.source == PostImpression.Source.FOR_YOU
        assert imp.position == 0


# =============================================================================
# 6. GET /api/feed/transparency/
# =============================================================================


@pytest.mark.django_db
class TestFeedTransparencyEndpoint:
    def test_acessivel_sem_autenticacao_sem_limiares_internos_nem_pii(self):
        sentinel_user = UserFactory(username="secretuser999", email="secret999@example.com")

        resp = APIClient().get("/api/feed/transparency/")
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()

        expected_keys = {
            "weights_version",
            "weight_affinity",
            "weight_save",
            "weight_like",
            "weight_healthy_convo",
            "weight_hide",
            "weight_report",
            "smoothing_alpha",
            "healthy_convo_cap",
            "freshness_halflife_hours",
            "author_repeat_gamma",
            "author_page_cap",
            "in_network_share",
            "new_author_exploration_share",
            "control_slice_ratio",
            "negative_signals_normalization",
        }
        assert expected_keys.issubset(data.keys())
        assert data["weights_version"] == FEED_WEIGHTS_VERSION

        serialized = json.dumps(data)
        for forbidden_term in (
            "hide_rate_limit",
            "report_rate_limit",
            "trusted_account_min_age_days",
            "new_author_min_age_hours",
            "InternalAbuseThresholds",
            sentinel_user.email,
            sentinel_user.username,
            str(sentinel_user.id),
        ):
            assert forbidden_term not in serialized


# =============================================================================
# 7. GET/PATCH /api/users/settings/
# =============================================================================


@pytest.mark.django_db
class TestUserSettingsFeedPreferences:
    def test_get_e_patch_normaliza_hashtags_rejeita_mais_de_20_e_invalida_cache(self):
        user = UserFactory()
        client = auth_client(user)

        r_get = client.get("/api/users/settings/")
        assert r_get.status_code == status.HTTP_200_OK
        assert r_get.json()["algorithmic_feed_enabled"] is True
        assert r_get.json()["preferred_hashtags"] == []

        ver_key = f"feed:foryou:ver:{user.id}"
        invalidate_user_feed_cache(user.id)
        v_before = int(cache.get(ver_key))

        r_patch = client.patch(
            "/api/users/settings/",
            {
                "algorithmic_feed_enabled": False,
                "preferred_hashtags": ["  #Python ", "ARTE", "python", "", "   ", "#Django"],
            },
            format="json",
        )
        assert r_patch.status_code == status.HTTP_200_OK
        body = r_patch.json()
        assert body["algorithmic_feed_enabled"] is False
        assert body["preferred_hashtags"] == ["python", "arte", "django"]

        profile = UserProfile.objects.get(user=user)
        assert profile.algorithmic_feed_enabled is False
        assert profile.preferred_hashtags == ["python", "arte", "django"]
        assert int(cache.get(ver_key)) > v_before

        # Mais de 20 tags deve falhar com 400 sem sobrescrever preferências atuais
        too_many = [f"tag{i}" for i in range(MAX_PREFERRED_HASHTAGS + 1)]
        r_over = client.patch(
            "/api/users/settings/",
            {"preferred_hashtags": too_many},
            format="json",
        )
        assert r_over.status_code == status.HTTP_400_BAD_REQUEST
        profile.refresh_from_db()
        assert profile.preferred_hashtags == ["python", "arte", "django"]

    def test_regressao_patch_settings_normaliza_multiplos_hashes_e_deduplica(self):
        user = UserFactory()
        client = auth_client(user)

        resp = client.patch(
            "/api/users/settings/",
            {"preferred_hashtags": ["# #tag", "tag"]},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.json()["preferred_hashtags"] == ["tag"]

        profile = UserProfile.objects.get(user=user)
        assert profile.preferred_hashtags == ["tag"]
