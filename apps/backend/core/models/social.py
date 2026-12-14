import uuid6
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

MAX_PROFILE_HIGHLIGHTS = 5


class Follow(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", _("Ativo")
        PENDING = "pending", _("Pendente")

    follower = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="following",
    )
    followed = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="followers",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    is_close_friend = models.BooleanField(default=False)
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
    )

    class Meta:
        db_table = "social_follow"
        verbose_name = _("seguimento")
        verbose_name_plural = _("seguimentos")
        constraints = [
            models.UniqueConstraint(fields=["follower", "followed"], name="unique_follow"),
            models.CheckConstraint(
                condition=~Q(follower=models.F("followed")),
                name="no_self_follow",
            ),
        ]

    def __str__(self):
        return f"{self.follower_id} → {self.followed_id}"


class Block(models.Model):
    blocker = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="blocking",
    )
    blocked = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="blocked_by",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "social_block"
        verbose_name = _("bloqueio")
        verbose_name_plural = _("bloqueios")
        constraints = [
            models.UniqueConstraint(fields=["blocker", "blocked"], name="unique_block"),
            models.CheckConstraint(
                condition=~Q(blocker=models.F("blocked")),
                name="no_self_block",
            ),
        ]
        indexes = [
            models.Index(fields=["blocker", "blocked"], name="block_blocker_blocked_idx"),
            models.Index(fields=["blocked", "blocker"], name="block_blocked_blocker_idx"),
        ]

    def __str__(self):
        return f"{self.blocker_id} ✕ {self.blocked_id}"


class Mute(models.Model):
    muter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="muting",
    )
    muted = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="muted_by",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "social_mute"
        verbose_name = _("silenciamento")
        verbose_name_plural = _("silenciamentos")
        constraints = [
            models.UniqueConstraint(fields=["muter", "muted"], name="unique_mute"),
            models.CheckConstraint(
                condition=~Q(muter=models.F("muted")),
                name="no_self_mute",
            ),
        ]
        indexes = [
            models.Index(fields=["muter", "muted"], name="mute_muter_muted_idx"),
            models.Index(fields=["muted", "muter"], name="mute_muted_muter_idx"),
        ]

    def __str__(self):
        return f"{self.muter_id} 🔇 {self.muted_id}"


class ProfileHighlight(models.Model):
    class Kind(models.TextChoices):
        POST = "post", _("Publicação")
        PHOTO = "photo", _("Foto")

    id = models.UUIDField(primary_key=True, default=uuid6.uuid7, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile_highlights",
    )
    kind = models.CharField(max_length=10, choices=Kind.choices)
    post = models.ForeignKey(
        "core.Post",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="profile_highlights",
    )
    image = models.ImageField(upload_to="profile_highlights/", null=True, blank=True)
    caption = models.CharField(max_length=120, blank=True, default="")
    position = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "social_profile_highlight"
        verbose_name = _("destaque do perfil")
        verbose_name_plural = _("destaques do perfil")
        ordering = ["position", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "post"],
                condition=Q(post__isnull=False),
                name="unique_user_highlight_post",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "position", "-created_at"], name="highlight_user_pos_idx"),
        ]

    def __str__(self):
        return f"{self.user_id} 📌 {self.kind}:{self.post_id or self.id}"
