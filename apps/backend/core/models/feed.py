import uuid6
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .posts import Post


class FeedFeedback(models.Model):
    """
    Feedback explícito do usuário sobre itens do feed (spec Rev 3 §8).
    Garante unicidade por (user, feedback_type, value) para impedir inflação pelo mesmo usuário.
    """

    class FeedbackType(models.TextChoices):
        HIDE_POST = "hide_post", _("Ocultar publicação")
        LESS_SIMILAR = "less_similar", _("Menos publicações como esta")
        LESS_AUTHOR = "less_author", _("Menos deste autor")
        LESS_HASHTAG = "less_hashtag", _("Menos desta hashtag")
        MORE_HASHTAG = "more_hashtag", _("Mais desta hashtag")

    id = models.UUIDField(primary_key=True, default=uuid6.uuid7, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="feed_feedbacks",
    )
    post = models.ForeignKey(
        Post,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="feed_feedbacks",
    )
    feedback_type = models.CharField(max_length=20, choices=FeedbackType.choices)
    value = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "feed_feedback"
        verbose_name = _("feedback do feed")
        verbose_name_plural = _("feedbacks do feed")
        constraints = [
            models.UniqueConstraint(
                fields=["user", "feedback_type", "value"],
                name="unique_feed_feedback_user_type_value",
            ),
            models.CheckConstraint(
                condition=~Q(value=""),
                name="feed_feedback_value_not_blank",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "-created_at"], name="feed_fb_user_created_idx"),
            models.Index(fields=["created_at"], name="feed_fb_created_idx"),
        ]

    def _normalized_value(self) -> str:
        raw = (self.value or "").strip()
        if (
            self.feedback_type in (self.FeedbackType.HIDE_POST, self.FeedbackType.LESS_SIMILAR)
            and self.post_id
            and not raw
        ):
            return str(self.post_id)
        if self.feedback_type in (
            self.FeedbackType.LESS_HASHTAG,
            self.FeedbackType.MORE_HASHTAG,
        ):
            return raw.lstrip("#").strip().lower()
        return raw

    def clean(self):
        super().clean()
        self.value = self._normalized_value()
        if not self.value:
            raise ValidationError({"value": _("O valor do feedback não pode ficar vazio.")})

    def save(self, *args, **kwargs):
        self.value = self._normalized_value()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"FeedFeedback({self.user_id}, {self.feedback_type}, {self.value})"


class PostImpression(models.Model):
    """
    Registro mínimo de impressão de post no feed (spec Rev 3 §9 e §11).
    Armazena apenas IDs e metadados de exibição para deduplicação (14d) e medição (retenção 90d).
    """

    class Source(models.TextChoices):
        FOLLOWING = "following", _("Seguindo")
        FOR_YOU = "for_you", _("Para você")

    id = models.UUIDField(primary_key=True, default=uuid6.uuid7, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="post_impressions",
    )
    post = models.ForeignKey(
        Post,
        on_delete=models.CASCADE,
        related_name="impressions",
    )
    source = models.CharField(
        max_length=16,
        choices=Source.choices,
        default=Source.FOR_YOU,
    )
    reason = models.CharField(max_length=32, blank=True, default="")
    position = models.PositiveSmallIntegerField(default=0)
    qualified = models.BooleanField(default=True)
    is_control = models.BooleanField(default=False)
    weights_version = models.CharField(max_length=32, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "feed_post_impression"
        verbose_name = _("impressão no feed")
        verbose_name_plural = _("impressões no feed")
        indexes = [
            models.Index(fields=["user", "-created_at"], name="feed_imp_user_created_idx"),
            models.Index(fields=["post", "qualified"], name="feed_imp_post_qual_idx"),
            models.Index(fields=["created_at"], name="feed_imp_created_idx"),
        ]

    def __str__(self):
        return f"PostImpression({self.user_id} -> {self.post_id}, {self.source})"


class PostEmbedding(models.Model):
    """
    Vetor de embedding semântico serializado em BinaryField (float32 normalizado)
    para compatibilidade com SQLite nos testes e evolução para Postgres/Rust.
    """

    post = models.OneToOneField(
        Post,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="embedding",
    )
    vector_bytes = models.BinaryField(
        help_text=_("Vetor numpy float32 normalizado serializado."),
    )
    model_name = models.CharField(
        max_length=100,
        default="paraphrase-multilingual-MiniLM-L12-v2",
    )
    computed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "feed_post_embedding"
        verbose_name = _("embedding de publicação")
        verbose_name_plural = _("embeddings de publicações")

    def __str__(self):
        return f"PostEmbedding({self.post_id}, {self.model_name})"
