"""
Testes unitários e de invariantes do motor ético "Para Você" (Rev 3 — Caminho A).
Escritos test-first para a Wave 11b (Passo 3a).
"""

import array
import json
import math
import pathlib
from datetime import timedelta

import jsonschema
import pytest
from django.test import override_settings
from django.utils import timezone

from comments.models import Comment
from core.factories import (
    BlockFactory,
    FeedFeedbackFactory,
    FollowFactory,
    PostFactory,
    PostImpressionFactory,
    UserFactory,
)
from core.models import (
    FeedFeedback,
    Hashtag,
    Mute,
    Post,
    PostBookmark,
    PostEmbedding,
    PostLike,
    Report,
)
from core.services.feed_constants import (
    AUTHOR_PAGE_CAP,
    FEED_WEIGHTS_VERSION,
    HEALTHY_CONVO_CAP,
    NEW_AUTHOR_EXPLORATION_SHARE,
    SMOOTHING_ALPHA,
)
from core.services.feed_ranking import (
    build_user_feed_context,
    rank_for_you_detailed,
    rank_for_you_skeleton,
)
from core.services.feed_stats import (
    build_reference_snapshot,
    compute_empirical_percentile,
    compute_healthy_convo_saturation,
    compute_smoothed_rate,
    normalize_absolute_penalty,
)

SCHEMA_PATH = (
    pathlib.Path(__file__).resolve().parent.parent.parent.parent
    / "docs"
    / "api"
    / "feed-contract.json"
)


def _age_user(user, days: int):
    """Ajusta date_joined do usuário para simular idade da conta."""
    user.__class__.objects.filter(pk=user.pk).update(
        date_joined=timezone.now() - timedelta(days=days)
    )
    user.refresh_from_db()
    return user


def _age_post(post, hours: float):
    """Ajusta created_at do post para simular idade."""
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


class TestFeedStatsMath:
    def test_suavizacao_bayesiana_evita_cem_por_cento_com_uma_impressao(self):
        # 1 impressão + 1 salvamento com mu=0.02 e alpha=100 não pode virar 1.0
        rate = compute_smoothed_rate(events=1, impressions=1, mu=0.02, alpha=SMOOTHING_ALPHA)
        assert rate < 0.05
        assert math.isclose(rate, (1 + 100 * 0.02) / 101, rel_tol=1e-6)

    def test_normalizacao_absoluta_negativa_zera_abaixo_ou_igual_a_media(self):
        assert normalize_absolute_penalty(rate=0.005, mu=0.01, limit=0.05) == 0.0
        assert normalize_absolute_penalty(rate=0.01, mu=0.01, limit=0.05) == 0.0
        assert math.isclose(
            normalize_absolute_penalty(rate=0.03, mu=0.01, limit=0.05),
            0.5,
            rel_tol=1e-6,
        )
        assert normalize_absolute_penalty(rate=0.20, mu=0.01, limit=0.05) == 1.0
        # População pequena onde mu >= limit: mantém zero em <= mu e rampa suave acima de mu
        assert normalize_absolute_penalty(rate=0.025, mu=0.025, limit=0.02) == 0.0
        assert 0.0 < normalize_absolute_penalty(rate=0.035, mu=0.025, limit=0.02) < 1.0

    def test_saturacao_logaritmica_conversa_saudavel(self):
        assert compute_healthy_convo_saturation(0) == 0.0
        mid = compute_healthy_convo_saturation(5, cap=HEALTHY_CONVO_CAP)
        full = compute_healthy_convo_saturation(HEALTHY_CONVO_CAP, cap=HEALTHY_CONVO_CAP)
        flood = compute_healthy_convo_saturation(500, cap=HEALTHY_CONVO_CAP)
        assert 0.0 < mid < 1.0
        assert math.isclose(full, 1.0, rel_tol=1e-6)
        assert flood == 1.0

    def test_percentil_empirico_lida_com_populacao_vazia_ou_uniforme(self):
        assert compute_empirical_percentile(0.5, []) == 0.0
        assert compute_empirical_percentile(0.0, [0.0, 0.0, 0.0]) == 0.0
        assert compute_empirical_percentile(0.2, [0.1, 0.2, 0.3]) == 0.5


@pytest.mark.django_db
class TestHealthyConversationK:
    def test_k_ignora_contas_novas_ocultos_deletados_e_duplicados(self):
        now = timezone.now()
        author = _age_user(UserFactory(), days=30)
        mature_1 = _age_user(UserFactory(), days=20)
        mature_2 = _age_user(UserFactory(), days=10)
        new_account = _age_user(UserFactory(), days=2)  # < 7 dias -> ignorado
        post = PostFactory(author=author)

        # 3 comentários do mesmo usuário maduro contam como 1 pessoa distinta
        for i in range(3):
            Comment.objects.create(post=post, author=mature_1, content_text=f"m1-{i}")
        # 1 comentário de outro usuário maduro -> total = 2
        Comment.objects.create(post=post, author=mature_2, content_text="m2")
        # Comentário de conta nova (< 7d) -> ignorado
        Comment.objects.create(post=post, author=new_account, content_text="spam")
        # Comentário oculto -> ignorado
        Comment.objects.create(
            post=post,
            author=_age_user(UserFactory(), days=25),
            content_text="hidden",
            is_hidden=True,
        )
        # Comentário deletado / autor nulo -> ignorado
        Comment.objects.create(
            post=post,
            author=None,
            content_text="[removido]",
            is_deleted=True,
        )

        snapshot = build_reference_snapshot(posts=[post], now=now)
        counts = snapshot.counts_by_post[post.id]
        assert counts.healthy_comments == 2

    def test_briga_de_comentarios_nao_supera_post_muito_salvo(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=60)
        author_tutorial = _age_user(UserFactory(), days=60)
        author_fight = _age_user(UserFactory(), days=60)

        tutorial = PostFactory(author=author_tutorial, content_text="Guia útil")
        fight = PostFactory(author=author_fight, content_text="Briga interminável")

        # Ambos têm 50 impressões qualificadas
        for _ in range(50):
            u = _age_user(UserFactory(), days=30)
            PostImpressionFactory(user=u, post=tutorial, qualified=True)
            PostImpressionFactory(user=u, post=fight, qualified=True)

        # Tutorial tem 18 salvamentos (S alto)
        for _ in range(18):
            PostBookmark.objects.create(user=_age_user(UserFactory(), days=30), post=tutorial)

        # Fight tem 25 comentaristas distintos maduros, mas 0 salvamentos e 0 curtidas
        for i in range(25):
            Comment.objects.create(
                post=fight,
                author=_age_user(UserFactory(), days=30),
                content_text=f"treta {i}",
            )

        result = rank_for_you_detailed(user=viewer, now=now, limit=10)
        ids = [item.post_id for item in result.items]
        assert ids.index(tutorial.id) < ids.index(fight.id)


@pytest.mark.django_db
class TestAlgorithmicOptOutAndPrivacy:
    def test_d1_opt_out_retorna_vazio_sem_perfilar(self):
        user = _age_user(UserFactory(), days=30)
        user.profile.algorithmic_feed_enabled = False
        user.profile.save(update_fields=["algorithmic_feed_enabled"])

        other = _age_user(UserFactory(), days=30)
        PostFactory(author=other)

        result = rank_for_you_detailed(user=user)
        assert result.is_opted_out is True
        assert result.items == []
        assert rank_for_you_skeleton(user=user) == []

    def test_privacidade_zero_vazamento_circle_privado_block_mute_visto_hide(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=40)

        # 1. Autor privado não seguido com post PUBLIC -> proibido out-of-network
        private_stranger = _age_user(UserFactory(), days=40)
        private_stranger.profile.is_private = True
        private_stranger.profile.save(update_fields=["is_private"])
        p_priv_stranger = PostFactory(author=private_stranger, visibility=Post.Visibility.PUBLIC)

        # 2. Autor seguido com post CIRCLE (sem close friend) -> proibido
        followed = _age_user(UserFactory(), days=40)
        FollowFactory(follower=viewer, followed=followed)
        p_circle = PostFactory(author=followed, visibility=Post.Visibility.CIRCLE)

        # 3. Autor bloqueado bilateralmente -> proibido
        blocked = _age_user(UserFactory(), days=40)
        BlockFactory(blocker=blocked, blocked=viewer)
        p_blocked = PostFactory(author=blocked, visibility=Post.Visibility.PUBLIC)

        # 4. Autor silenciado (Mute) -> proibido
        muted = _age_user(UserFactory(), days=40)
        Mute.objects.create(muter=viewer, muted=muted)
        p_muted = PostFactory(author=muted, visibility=Post.Visibility.PUBLIC)

        # 5. Post já visto nos últimos 14d -> proibido
        seen_author = _age_user(UserFactory(), days=40)
        p_seen = PostFactory(author=seen_author, visibility=Post.Visibility.PUBLIC)
        PostImpressionFactory(user=viewer, post=p_seen, created_at=now - timedelta(days=3))

        # 6. Post com hide_post individual -> proibido
        hidden_fb_author = _age_user(UserFactory(), days=40)
        p_hide_fb = PostFactory(author=hidden_fb_author, visibility=Post.Visibility.PUBLIC)
        FeedFeedbackFactory(
            user=viewer,
            post=p_hide_fb,
            feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
        )

        # 7. Post expirado ou is_hidden=True -> proibido
        p_expired = PostFactory(
            author=seen_author,
            visibility=Post.Visibility.PUBLIC,
            expires_at=now - timedelta(hours=1),
        )
        p_hidden_mod = PostFactory(
            author=seen_author,
            visibility=Post.Visibility.PUBLIC,
            is_hidden=True,
        )

        # 8. Post elegível público
        valid_author = _age_user(UserFactory(), days=40)
        p_valid = PostFactory(author=valid_author, visibility=Post.Visibility.PUBLIC)

        items = rank_for_you_skeleton(user=viewer, now=now, limit=20)
        returned_ids = {item.post_id for item in items}

        assert returned_ids == {p_valid.id}
        for forbidden in (
            p_priv_stranger,
            p_circle,
            p_blocked,
            p_muted,
            p_seen,
            p_hide_fb,
            p_expired,
            p_hidden_mod,
        ):
            assert forbidden.id not in returned_ids


@pytest.mark.django_db
class TestFeedbackSignalsAndDecay:
    def test_conflito_more_vs_less_hashtag_vence_mais_recente(self):
        now = timezone.now()
        user = _age_user(UserFactory(), days=40)

        # Para #arte: less_hashtag veio depois de more_hashtag -> vence less
        FeedFeedback.objects.create(
            user=user,
            feedback_type=FeedFeedback.FeedbackType.MORE_HASHTAG,
            value="#Arte",
            created_at=now - timedelta(days=5),
        )
        FeedFeedback.objects.create(
            user=user,
            feedback_type=FeedFeedback.FeedbackType.LESS_HASHTAG,
            value="arte",
            created_at=now - timedelta(days=1),
        )

        # Para #musica: more_hashtag veio depois de less_hashtag -> vence more
        FeedFeedback.objects.create(
            user=user,
            feedback_type=FeedFeedback.FeedbackType.LESS_HASHTAG,
            value="musica",
            created_at=now - timedelta(days=5),
        )
        FeedFeedback.objects.create(
            user=user,
            feedback_type=FeedFeedback.FeedbackType.MORE_HASHTAG,
            value="musica",
            created_at=now - timedelta(hours=2),
        )

        ctx = build_user_feed_context(user=user, now=now)
        assert "arte" in ctx.disliked_hashtags
        assert "arte" not in ctx.liked_feedback_hashtags
        assert "musica" in ctx.liked_feedback_hashtags
        assert "musica" not in ctx.disliked_hashtags

    def test_d2_less_author_penaliza_com_decaimento_sem_afetar_outro_usuario(self):
        now = timezone.now()
        viewer_disliker = _age_user(UserFactory(), days=40)
        viewer_neutral = _age_user(UserFactory(), days=40)

        author_a = _age_user(UserFactory(), days=40)
        author_b = _age_user(UserFactory(), days=40)
        FollowFactory(follower=viewer_disliker, followed=author_a)
        FollowFactory(follower=viewer_disliker, followed=author_b)
        FollowFactory(follower=viewer_neutral, followed=author_a)
        FollowFactory(follower=viewer_neutral, followed=author_b)

        post_a = _age_post(PostFactory(author=author_a), hours=2)
        post_b = _age_post(PostFactory(author=author_b), hours=2)

        # Dá um leve bônus global em A para garantir que sem penalidade A > B
        PostBookmark.objects.create(user=_age_user(UserFactory(), days=30), post=post_a)

        # viewer_disliker pede "menos deste autor" recentemente para author_a
        FeedFeedback.objects.create(
            user=viewer_disliker,
            feedback_type=FeedFeedback.FeedbackType.LESS_AUTHOR,
            value=str(author_a.id),
            created_at=now - timedelta(hours=1),
        )

        res_disliker = rank_for_you_detailed(user=viewer_disliker, now=now, limit=10)
        res_neutral = rank_for_you_detailed(user=viewer_neutral, now=now, limit=10)

        ids_disliker = [i.post_id for i in res_disliker.items]
        ids_neutral = [i.post_id for i in res_neutral.items]
        # Não exclui permanentemente, mas rebaixa para baixo de B
        assert post_a.id in ids_disliker
        assert ids_disliker.index(post_b.id) < ids_disliker.index(post_a.id)
        # Para usuário neutro, A continua acima de B
        assert ids_neutral.index(post_a.id) < ids_neutral.index(post_b.id)

        # Após > 90 dias, a penalidade expira
        FeedFeedback.objects.filter(user=viewer_disliker).update(
            created_at=now - timedelta(days=95)
        )
        res_expired = rank_for_you_detailed(user=viewer_disliker, now=now, limit=10)
        ids_expired = [i.post_id for i in res_expired.items]
        assert ids_expired.index(post_a.id) < ids_expired.index(post_b.id)


@pytest.mark.django_db
class TestDiversityMixQuotasAndTieBreak:
    def test_teto_dois_posts_por_autor_e_decaimento_gamma(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=40)
        prolific = _age_user(UserFactory(), days=40)
        other = _age_user(UserFactory(), days=40)
        FollowFactory(follower=viewer, followed=prolific)
        FollowFactory(follower=viewer, followed=other)

        p_prolific = [_age_post(PostFactory(author=prolific), hours=1 + i) for i in range(5)]
        p_other = _age_post(PostFactory(author=other), hours=2)

        for p in p_prolific:
            PostBookmark.objects.create(user=_age_user(UserFactory(), days=20), post=p)

        items = rank_for_you_skeleton(user=viewer, now=now, limit=10)
        prolific_count = sum(1 for i in items if i.post_id in {p.id for p in p_prolific})
        assert prolific_count <= AUTHOR_PAGE_CAP
        assert p_other.id in {i.post_id for i in items}

    def test_cota_exploracao_autor_novo_respeita_dez_por_cento_e_gate_antispam(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=60)

        # 10 autores maduros in-network e 10 out-of-network
        for _ in range(10):
            f = _age_user(UserFactory(), days=60)
            FollowFactory(follower=viewer, followed=f)
            PostFactory(author=f)
            o = _age_user(UserFactory(), days=60)
            PostFactory(author=o)

        # 3 autores novos legítimos (conta com 5 dias, 1 post cada)
        legit_new_posts = []
        for _ in range(3):
            na = _age_user(UserFactory(), days=5)
            legit_new_posts.append(PostFactory(author=na))

        # 1 autor recém-criado (< 2h) não passa no gate anti-spam para cota new_author
        fresh_spammer = UserFactory()  # date_joined = now
        p_fresh = PostFactory(author=fresh_spammer)

        items = rank_for_you_skeleton(user=viewer, now=now, limit=20)
        new_author_items = [i for i in items if i.reason == "new_author"]
        max_allowed = int(20 * NEW_AUTHOR_EXPLORATION_SHARE)
        assert len(new_author_items) <= max_allowed
        assert len(new_author_items) >= 1
        assert all(i.post_id != p_fresh.id for i in new_author_items)

    def test_mix_aproximado_50_50_in_e_out_of_network(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=60)

        in_ids = set()
        for _ in range(12):
            f = _age_user(UserFactory(), days=60)
            FollowFactory(follower=viewer, followed=f)
            in_ids.add(PostFactory(author=f).id)

        out_ids = set()
        for _ in range(12):
            o = _age_user(UserFactory(), days=60)
            out_ids.add(PostFactory(author=o).id)

        items = rank_for_you_skeleton(user=viewer, now=now, limit=20)
        assert len(items) == 20
        in_count = sum(1 for i in items if i.post_id in in_ids)
        out_count = sum(1 for i in items if i.post_id in out_ids)
        assert 8 <= in_count <= 12
        assert 8 <= out_count <= 12

    @override_settings(FEED_HIDE_RATE_LIMIT=0.05, FEED_REPORT_RATE_LIMIT=0.02)
    def test_desempate_deterministico_quando_score_bruto_zerado(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=40)

        # Dois autores fora da rede com zero afinidade e muitas denúncias -> Score_bruto == 0
        a1 = _age_user(UserFactory(), days=40)
        a2 = _age_user(UserFactory(), days=40)
        p_older = _age_post(PostFactory(author=a1), hours=24)
        p_newer = _age_post(PostFactory(author=a2), hours=2)

        for p in (p_older, p_newer):
            for _ in range(4):
                reporter = _age_user(UserFactory(), days=30)
                Report.objects.create(
                    reporter=reporter,
                    target_type=Report.TargetType.POST,
                    target_id=str(p.id),
                    reason=Report.Reason.SPAM,
                )

        res1 = rank_for_you_detailed(user=viewer, now=now, limit=10)
        res2 = rank_for_you_detailed(user=viewer, now=now, limit=10)
        assert [i.post_id for i in res1.items] == [i.post_id for i in res2.items]
        assert res1.breakdowns[p_older.id].raw_score == 0.0
        assert res1.breakdowns[p_newer.id].raw_score == 0.0
        # Mais recente tem maior F_frescor e vence no desempate
        ids = [i.post_id for i in res1.items]
        assert ids.index(p_newer.id) < ids.index(p_older.id)

    def test_cold_start_usa_preferred_hashtags_e_mais_salvos_diversificados(self):
        now = timezone.now()
        cold_user = _age_user(UserFactory(), days=10)
        cold_user.profile.preferred_hashtags = ["python"]
        cold_user.profile.save(update_fields=["preferred_hashtags"])

        a1 = _age_user(UserFactory(), days=40)
        a2 = _age_user(UserFactory(), days=40)
        p_py = PostFactory(author=a1, content_text="Dica Python")
        _attach_tags(p_py, "python")
        p_other = PostFactory(author=a2, content_text="Outro assunto")
        _attach_tags(p_other, "culinaria")

        items = rank_for_you_skeleton(user=cold_user, now=now, limit=10)
        ids = [i.post_id for i in items]
        assert ids.index(p_py.id) < ids.index(p_other.id)
        py_item = next(i for i in items if i.post_id == p_py.id)
        assert py_item.reason == "hashtag_affinity"
        assert py_item.explanation == "python"

    def test_embedding_opcional_reforca_afinidade_sem_quebrar_quando_ausente(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=40)
        a_seed = _age_user(UserFactory(), days=40)
        a_match = _age_user(UserFactory(), days=40)
        a_diff = _age_user(UserFactory(), days=40)

        p_seed = PostFactory(author=a_seed)
        PostBookmark.objects.create(user=viewer, post=p_seed)
        PostImpressionFactory(user=viewer, post=p_seed, created_at=now - timedelta(days=1))
        PostEmbedding.objects.create(post=p_seed, vector_bytes=_make_vector_bytes([1.0, 0.0, 0.0]))

        p_match = PostFactory(author=a_match)
        PostEmbedding.objects.create(
            post=p_match, vector_bytes=_make_vector_bytes([0.95, 0.05, 0.0])
        )

        p_diff = PostFactory(author=a_diff)
        PostEmbedding.objects.create(post=p_diff, vector_bytes=_make_vector_bytes([0.0, 1.0, 0.0]))

        p_no_emb = PostFactory(author=_age_user(UserFactory(), days=40))

        res = rank_for_you_detailed(user=viewer, now=now, limit=10)
        assert res.breakdowns[p_match.id].affinity > res.breakdowns[p_diff.id].affinity
        assert p_no_emb.id in {i.post_id for i in res.items}

    def test_itens_skeleton_respeitam_schema_feed_contract(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=40)
        viewer.profile.preferred_hashtags = ["muito_longa_" + "x" * 60]
        viewer.profile.save(update_fields=["preferred_hashtags"])

        followed = _age_user(UserFactory(), days=40)
        FollowFactory(follower=viewer, followed=followed)
        PostFactory(author=followed)

        out_author = _age_user(UserFactory(), days=40)
        p_tag = PostFactory(author=out_author)
        _attach_tags(p_tag, viewer.profile.preferred_hashtags[0][:50])

        items = rank_for_you_skeleton(user=viewer, now=now, limit=10)
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        payload = {
            "items": [
                {
                    "post_id": str(i.post_id),
                    "reason": i.reason,
                    "cursor": str(i.post_id),
                    **({"explanation": i.explanation} if i.explanation is not None else {}),
                }
                for i in items
            ],
            "next_cursor": None,
        }
        jsonschema.validate(instance=payload, schema=schema)
        assert FEED_WEIGHTS_VERSION == "rev3-f0"

    def test_less_hashtag_anulando_tag_positiva_nao_gera_explanation_falsa(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=40)
        viewer.profile.preferred_hashtags = ["arte"]
        viewer.profile.save(update_fields=["preferred_hashtags"])

        FeedFeedbackFactory(
            user=viewer,
            post=None,
            feedback_type=FeedFeedback.FeedbackType.LESS_HASHTAG,
            value="drama",
        )

        out_author = _age_user(UserFactory(), days=40)
        post = PostFactory(author=out_author)
        _attach_tags(post, "arte", "drama")

        res = rank_for_you_detailed(user=viewer, now=now, limit=10)
        bd = res.breakdowns[post.id]
        assert bd.affinity == 0.0
        assert bd.matched_hashtag is None
        item = next(i for i in res.items if i.post_id == post.id)
        assert item.reason != "hashtag_affinity"
        assert item.explanation is None

    def test_less_hashtag_bloqueia_sequestro_de_tag_positiva_e_saved_by_following(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=40)
        viewer.profile.preferred_hashtags = ["arte"]
        viewer.profile.save(update_fields=["preferred_hashtags"])

        friend = _age_user(UserFactory(), days=40)
        FollowFactory(follower=viewer, followed=friend)

        # Viewer engajou bastante em #arte para reforçar engaged_hashtags["arte"]
        calm_seed_author = _age_user(UserFactory(), days=40)
        for _ in range(3):
            p_eng = PostFactory(author=calm_seed_author)
            _attach_tags(p_eng, "arte")
            PostBookmark.objects.create(user=viewer, post=p_eng)
            PostImpressionFactory(user=viewer, post=p_eng, created_at=now - timedelta(days=1))

        FeedFeedbackFactory(
            user=viewer,
            post=None,
            feedback_type=FeedFeedback.FeedbackType.LESS_HASHTAG,
            value="politica",
        )

        out_a = _age_user(UserFactory(), days=40)
        out_b = _age_user(UserFactory(), days=40)
        out_c = _age_user(UserFactory(), days=40)

        p_hijack = _age_post(
            PostFactory(author=out_a, content_text="Briga #arte #politica"), hours=1
        )
        _attach_tags(p_hijack, "arte", "politica")

        p_saved_pol = _age_post(
            PostFactory(author=out_b, content_text="Salvo pelo amigo #politica"), hours=1
        )
        _attach_tags(p_saved_pol, "politica")
        PostBookmark.objects.create(user=friend, post=p_saved_pol)

        p_calm = _age_post(PostFactory(author=out_c, content_text="Pintura #arte"), hours=1)
        _attach_tags(p_calm, "arte")

        res = rank_for_you_detailed(user=viewer, now=now, limit=10)
        ids = [i.post_id for i in res.items]

        assert res.breakdowns[p_hijack.id].affinity == 0.0
        assert res.breakdowns[p_hijack.id].matched_hashtag is None
        assert res.breakdowns[p_saved_pol.id].affinity == 0.0
        assert ids.index(p_calm.id) < ids.index(p_hijack.id)
        assert ids.index(p_calm.id) < ids.index(p_saved_pol.id)
        item_hijack = next(i for i in res.items if i.post_id == p_hijack.id)
        item_saved = next(i for i in res.items if i.post_id == p_saved_pol.id)
        assert item_hijack.reason == "recommended"
        assert item_hijack.explanation is None
        assert item_saved.reason == "recommended"

    def test_contas_novas_nao_inflam_likes_saves_nem_impressoes_no_ranking(self):
        now = timezone.now()
        author = _age_user(UserFactory(), days=40)
        post_new_only = PostFactory(author=author, visibility=Post.Visibility.PUBLIC)

        for _ in range(8):
            fresh = _age_user(UserFactory(), days=2)
            PostImpressionFactory(user=fresh, post=post_new_only, qualified=True)
            PostBookmark.objects.create(user=fresh, post=post_new_only)
            PostLike.objects.create(user=fresh, post=post_new_only)

        snapshot = build_reference_snapshot(posts=[post_new_only], now=now)
        counts = snapshot.counts_by_post[post_new_only.id]
        assert counts.qualified_impressions == 0
        assert counts.saves == 0
        assert counts.likes == 0

    def test_cota_new_author_exclui_less_hashtag_e_less_author(self):
        now = timezone.now()
        viewer = _age_user(UserFactory(), days=60)
        viewer.profile.preferred_hashtags = ["arte"]
        viewer.profile.save(update_fields=["preferred_hashtags"])

        # População madura saudável para preencher limit=10 sem precisar de backfill
        for _ in range(10):
            mature = _age_user(UserFactory(), days=60)
            p_ok = _age_post(PostFactory(author=mature, visibility=Post.Visibility.PUBLIC), hours=2)
            _attach_tags(p_ok, "arte")

        new_disliked_tag = _age_user(UserFactory(), days=5)
        p_new_tag = _age_post(
            PostFactory(author=new_disliked_tag, visibility=Post.Visibility.PUBLIC), hours=1
        )
        _attach_tags(p_new_tag, "politica", "arte")

        new_less_author = _age_user(UserFactory(), days=5)
        p_new_author = _age_post(
            PostFactory(author=new_less_author, visibility=Post.Visibility.PUBLIC), hours=1
        )
        _attach_tags(p_new_author, "arte")

        FeedFeedbackFactory(
            user=viewer,
            post=None,
            feedback_type=FeedFeedback.FeedbackType.LESS_HASHTAG,
            value="politica",
        )
        FeedFeedbackFactory(
            user=viewer,
            post=None,
            feedback_type=FeedFeedback.FeedbackType.LESS_AUTHOR,
            value=str(new_less_author.id),
        )

        items = rank_for_you_skeleton(user=viewer, now=now, limit=10)
        new_author_ids = {i.post_id for i in items if i.reason == "new_author"}
        assert p_new_tag.id not in new_author_ids
        assert p_new_author.id not in new_author_ids
