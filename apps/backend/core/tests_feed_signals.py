"""
Testes dos modelos de sinais do feed e preferências em UserProfile (Wave 11a — Passo 2).
Test-first: cobre defaults (D1/D5), constraints anti-duplicação, índices, CASCADE LGPD e factories.
"""

import uuid

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction

from core.factories import FeedFeedbackFactory, PostFactory, PostImpressionFactory, UserFactory
from core.models import FeedFeedback, PostEmbedding, PostImpression, UserProfile


@pytest.mark.django_db
class TestUserProfileFeedSettings:
    def test_algorithmic_feed_enabled_default_is_true_per_d1(self):
        user = UserFactory()
        profile = UserProfile.objects.get(user=user)
        assert profile.algorithmic_feed_enabled is True
        assert profile.preferred_hashtags == []

    def test_preferred_hashtags_not_shared_mutable_default(self):
        u1 = UserFactory()
        u2 = UserFactory()
        p1 = UserProfile.objects.get(user=u1)
        p2 = UserProfile.objects.get(user=u2)

        p1.preferred_hashtags.append("fotografia")
        p1.save()

        p2.refresh_from_db()
        assert p2.preferred_hashtags == []

    def test_can_disable_algorithmic_feed_and_save_hashtags(self):
        user = UserFactory()
        profile = UserProfile.objects.get(user=user)
        profile.algorithmic_feed_enabled = False
        profile.preferred_hashtags = ["arte", "musica"]
        profile.save()

        profile.refresh_from_db()
        assert profile.algorithmic_feed_enabled is False
        assert profile.preferred_hashtags == ["arte", "musica"]


@pytest.mark.django_db
class TestFeedFeedbackModel:
    def test_create_hide_post_populates_value_and_uses_uuid7(self):
        user = UserFactory()
        post = PostFactory()
        fb = FeedFeedback.objects.create(
            user=user,
            post=post,
            feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
        )
        assert isinstance(fb.id, uuid.UUID)
        assert fb.value == str(post.id)
        assert "hide_post" in str(fb)
        assert FeedFeedback._meta.db_table == "feed_feedback"

    def test_hashtag_value_is_normalized_before_uniqueness_check(self):
        user = UserFactory()
        fb = FeedFeedback.objects.create(
            user=user,
            feedback_type=FeedFeedback.FeedbackType.LESS_HASHTAG,
            value="  #Fotografia  ",
        )
        assert fb.value == "fotografia"

        with pytest.raises(IntegrityError):
            with transaction.atomic():
                FeedFeedback.objects.create(
                    user=user,
                    feedback_type=FeedFeedback.FeedbackType.LESS_HASHTAG,
                    value="fotografia",
                )

    def test_unique_constraint_rejects_duplicate_hide_post_and_less_author(self):
        user = UserFactory()
        author = UserFactory()
        post1 = PostFactory(author=author)
        post2 = PostFactory(author=author)

        FeedFeedback.objects.create(
            user=user,
            post=post1,
            feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
        )
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                FeedFeedback.objects.create(
                    user=user,
                    post=post1,
                    feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
                )

        # Mesmo com contexto `post` diferente ou None, não duplica less_author para o mesmo autor
        FeedFeedback.objects.create(
            user=user,
            post=post1,
            feedback_type=FeedFeedback.FeedbackType.LESS_AUTHOR,
            value=str(author.id),
        )
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                FeedFeedback.objects.create(
                    user=user,
                    post=post2,
                    feedback_type=FeedFeedback.FeedbackType.LESS_AUTHOR,
                    value=str(author.id),
                )

    def test_different_users_can_submit_same_feedback_independently(self):
        u1 = UserFactory()
        u2 = UserFactory()
        post = PostFactory()

        fb1 = FeedFeedback.objects.create(
            user=u1,
            post=post,
            feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
        )
        fb2 = FeedFeedback.objects.create(
            user=u2,
            post=post,
            feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
        )
        assert fb1.pk != fb2.pk

    def test_empty_value_without_post_is_rejected_by_clean_and_db_check(self):
        user = UserFactory()
        fb = FeedFeedback(
            user=user,
            feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
            post=None,
            value="",
        )
        with pytest.raises(ValidationError):
            fb.full_clean()

        with pytest.raises(IntegrityError):
            with transaction.atomic():
                fb.save()

    def test_cascade_on_user_and_post_delete(self):
        user = UserFactory()
        author = UserFactory()
        post = PostFactory(author=author)

        fb_post = FeedFeedback.objects.create(
            user=user,
            post=post,
            feedback_type=FeedFeedback.FeedbackType.HIDE_POST,
        )
        fb_author = FeedFeedback.objects.create(
            user=user,
            feedback_type=FeedFeedback.FeedbackType.LESS_AUTHOR,
            value=str(author.id),
        )

        post.delete()
        fb_post.refresh_from_db()
        assert fb_post.post is None
        assert fb_post.value != ""
        assert FeedFeedback.objects.filter(pk=fb_author.pk).exists()

        user.delete()
        assert not FeedFeedback.objects.filter(pk__in=[fb_post.pk, fb_author.pk]).exists()

    def test_post_delete_preserves_less_author_with_post_set_null(self):
        user = UserFactory()
        author = UserFactory()
        post = PostFactory(author=author)

        fb = FeedFeedback.objects.create(
            user=user,
            post=post,
            feedback_type=FeedFeedback.FeedbackType.LESS_AUTHOR,
            value=str(author.id),
        )

        post.delete()
        fb.refresh_from_db()
        assert fb.post is None
        assert fb.value == str(author.id)
        fb.full_clean()
        fb.save()
        fb.refresh_from_db()
        assert fb.value == str(author.id)

    def test_post_delete_preserves_less_hashtag_and_more_hashtag_with_post_set_null(self):
        user = UserFactory()
        post = PostFactory()

        fb_less = FeedFeedback.objects.create(
            user=user,
            post=post,
            feedback_type=FeedFeedback.FeedbackType.LESS_HASHTAG,
            value="#Fotografia",
        )
        fb_more = FeedFeedback.objects.create(
            user=user,
            post=post,
            feedback_type=FeedFeedback.FeedbackType.MORE_HASHTAG,
            value="#Arte",
        )

        post.delete()
        fb_less.refresh_from_db()
        fb_more.refresh_from_db()
        assert fb_less.post is None
        assert fb_less.value == "fotografia"
        assert fb_more.post is None
        assert fb_more.value == "arte"

    def test_user_delete_removes_all_feed_feedbacks_via_cascade(self):
        user = UserFactory()
        author = UserFactory()
        post = PostFactory(author=author)

        fb_author = FeedFeedback.objects.create(
            user=user,
            post=post,
            feedback_type=FeedFeedback.FeedbackType.LESS_AUTHOR,
            value=str(author.id),
        )
        fb_tag = FeedFeedback.objects.create(
            user=user,
            feedback_type=FeedFeedback.FeedbackType.MORE_HASHTAG,
            value="ciencia",
        )

        post.delete()
        assert FeedFeedback.objects.filter(pk=fb_author.pk).exists()

        user.delete()
        assert not FeedFeedback.objects.filter(pk__in=[fb_author.pk, fb_tag.pk]).exists()

    def test_unique_constraint_holds_after_post_set_null(self):
        user = UserFactory()
        author = UserFactory()
        post1 = PostFactory(author=author)
        post2 = PostFactory(author=author)

        FeedFeedback.objects.create(
            user=user,
            post=post1,
            feedback_type=FeedFeedback.FeedbackType.LESS_AUTHOR,
            value=str(author.id),
        )
        post1.delete()

        with pytest.raises(IntegrityError):
            with transaction.atomic():
                FeedFeedback.objects.create(
                    user=user,
                    post=post2,
                    feedback_type=FeedFeedback.FeedbackType.LESS_AUTHOR,
                    value=str(author.id),
                )


@pytest.mark.django_db
class TestPostImpressionModel:
    def test_defaults_and_required_fields(self):
        user = UserFactory()
        post = PostFactory()
        imp = PostImpression.objects.create(
            user=user,
            post=post,
            source=PostImpression.Source.FOR_YOU,
            reason="recommended",
            position=3,
        )
        assert isinstance(imp.id, uuid.UUID)
        assert imp.qualified is True
        assert imp.is_control is False
        assert imp.weights_version == ""
        assert imp.position == 3
        assert PostImpression._meta.db_table == "feed_post_impression"
        assert str(post.id) in str(imp)

    def test_control_slice_and_weights_version_persist(self):
        imp = PostImpressionFactory(is_control=True, weights_version="rev3-f0")
        imp.refresh_from_db()
        assert imp.is_control is True
        assert imp.weights_version == "rev3-f0"

    def test_required_indexes_exist_in_meta_and_database(self):
        index_names = {idx.name for idx in PostImpression._meta.indexes}
        assert "feed_imp_user_created_idx" in index_names
        assert "feed_imp_post_qual_idx" in index_names

        with connection.cursor() as cursor:
            constraints = connection.introspection.get_constraints(
                cursor, PostImpression._meta.db_table
            )
        assert "feed_imp_user_created_idx" in constraints
        assert "feed_imp_post_qual_idx" in constraints

    def test_cascade_on_user_and_post_delete(self):
        u1 = UserFactory()
        u2 = UserFactory()
        p1 = PostFactory()
        p2 = PostFactory()

        i1 = PostImpressionFactory(user=u1, post=p1)
        i2 = PostImpressionFactory(user=u2, post=p2)

        p1.delete()
        assert not PostImpression.objects.filter(pk=i1.pk).exists()

        u2.delete()
        assert not PostImpression.objects.filter(pk=i2.pk).exists()


@pytest.mark.django_db
class TestPostEmbeddingModel:
    def test_create_and_cascade_on_post_delete(self):
        post = PostFactory()
        raw = b"\x00\x00\x80\x3f" * 4
        emb = PostEmbedding.objects.create(
            post=post,
            vector_bytes=raw,
            model_name="paraphrase-multilingual-MiniLM-L12-v2",
        )
        assert emb.pk == post.pk
        assert bytes(emb.vector_bytes) == raw
        assert PostEmbedding._meta.db_table == "feed_post_embedding"
        assert str(post.id) in str(emb)

        post.delete()
        assert not PostEmbedding.objects.filter(pk=post.pk).exists()


@pytest.mark.django_db
class TestWave11aFactories:
    def test_factories_create_valid_records(self):
        fb = FeedFeedbackFactory()
        imp = PostImpressionFactory()
        assert fb.pk is not None
        assert imp.pk is not None
