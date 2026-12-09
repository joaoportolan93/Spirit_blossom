"""
Serializers de feedback e impressões do feed "Para Você" (Wave 11b — R4).
Não acessa `Post.objects` diretamente (gate AST em tests_visibility.py).
"""

from __future__ import annotations

import uuid

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from core.models import FeedFeedback, PostImpression
from core.services.feed import normalize_hashtag
from core.services.feed_constants import MAX_IMPRESSIONS_BATCH


class FeedFeedbackCreateSerializer(serializers.Serializer):
    """Valida criação de feedback explícito do usuário sobre itens do feed."""

    feedback_type = serializers.ChoiceField(
        choices=FeedFeedback.FeedbackType.choices,
        required=True,
    )
    post_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    value = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=200,
        default="",
    )

    def validate(self, attrs):
        feedback_type = attrs["feedback_type"]
        post_id = attrs.get("post_id")
        value = (attrs.get("value") or "").strip()

        if feedback_type in (
            FeedFeedback.FeedbackType.HIDE_POST,
            FeedFeedback.FeedbackType.LESS_SIMILAR,
        ):
            if post_id is None:
                if not value:
                    msg = (
                        _("Publicação é obrigatória para ocultar.")
                        if feedback_type == FeedFeedback.FeedbackType.HIDE_POST
                        else _("Publicação é obrigatória para este feedback.")
                    )
                    raise serializers.ValidationError({"post_id": msg})
                try:
                    post_id = uuid.UUID(value)
                except (ValueError, TypeError, AttributeError):
                    raise serializers.ValidationError(
                        {"value": _("Identificador de publicação inválido.")}
                    )
                attrs["post_id"] = post_id
        elif feedback_type == FeedFeedback.FeedbackType.LESS_AUTHOR:
            if post_id is None:
                if not value:
                    raise serializers.ValidationError(
                        {"value": _("Autor ou publicação é obrigatório.")}
                    )
                try:
                    uuid.UUID(value)
                except (ValueError, TypeError, AttributeError):
                    raise serializers.ValidationError(
                        {"value": _("Identificador de autor inválido.")}
                    )
            elif value:
                try:
                    uuid.UUID(value)
                except (ValueError, TypeError, AttributeError):
                    raise serializers.ValidationError(
                        {"value": _("Identificador de autor inválido.")}
                    )
            attrs["value"] = value
        else:
            # MORE_HASHTAG / LESS_HASHTAG
            norm = normalize_hashtag(value)
            if not norm or any(c.isspace() for c in norm):
                raise serializers.ValidationError({"value": _("Hashtag inválida.")})
            attrs["value"] = norm

        return attrs


class FeedFeedbackReadSerializer(serializers.ModelSerializer):
    """Representação de leitura de feedback explícito do usuário."""

    post_id = serializers.UUIDField(read_only=True, allow_null=True)
    post_removed = serializers.SerializerMethodField()
    author_username = serializers.SerializerMethodField()
    post_excerpt = serializers.SerializerMethodField()

    class Meta:
        model = FeedFeedback
        fields = (
            "id",
            "feedback_type",
            "post_id",
            "post_removed",
            "author_username",
            "post_excerpt",
            "value",
            "created_at",
        )
        read_only_fields = (
            "id",
            "feedback_type",
            "post_id",
            "post_removed",
            "author_username",
            "post_excerpt",
            "value",
            "created_at",
        )

    def get_post_removed(self, obj) -> bool:
        return (
            obj.feedback_type
            in (
                FeedFeedback.FeedbackType.HIDE_POST,
                FeedFeedback.FeedbackType.LESS_SIMILAR,
            )
            and obj.post_id is None
        )

    def get_author_username(self, obj) -> str | None:
        return getattr(obj, "_author_username", None)

    def get_post_excerpt(self, obj) -> str | None:
        return getattr(obj, "_post_excerpt", None)


class FeedImpressionItemSerializer(serializers.Serializer):
    """Item individual de impressão enviado em lote pelo cliente."""

    post_id = serializers.UUIDField(required=True)
    source = serializers.ChoiceField(
        choices=PostImpression.Source.choices,
        required=False,
        default=PostImpression.Source.FOR_YOU,
    )
    reason = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=32,
        default="",
    )
    position = serializers.IntegerField(
        required=False,
        min_value=0,
        max_value=32767,
        default=0,
    )
    qualified = serializers.BooleanField(required=False, default=True)
    is_control = serializers.BooleanField(required=False, default=False)


class FeedImpressionBatchSerializer(serializers.Serializer):
    """Lote de impressões de feed limitado a MAX_IMPRESSIONS_BATCH (50) itens."""

    items = serializers.ListField(
        child=FeedImpressionItemSerializer(),
        allow_empty=False,
        max_length=MAX_IMPRESSIONS_BATCH,
    )
