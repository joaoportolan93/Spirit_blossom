from rest_framework import serializers

from core.models import Follow, ProfileHighlight
from core.serializers.posts import PostSerializer, _build_protected_media_url


class FollowSerializer(serializers.ModelSerializer):
    follower_username = serializers.CharField(source="follower.username", read_only=True)
    followed_username = serializers.CharField(source="followed.username", read_only=True)

    class Meta:
        model = Follow
        fields = ("id", "follower_username", "followed_username", "created_at", "is_close_friend")
        read_only_fields = ("id", "follower_username", "followed_username", "created_at")


class FollowRequestSerializer(serializers.ModelSerializer):
    """Serializer para GET /api/social/follow-requests/ — restrito a campos públicos."""

    username = serializers.CharField(source="follower.username", read_only=True)
    avatar = serializers.SerializerMethodField()

    class Meta:
        model = Follow
        fields = ("id", "username", "avatar", "created_at")
        read_only_fields = fields

    def get_avatar(self, obj) -> str | None:
        profile = getattr(obj.follower, "profile", None)
        if profile and profile.avatar:
            return profile.avatar.url
        return None


class ProfileHighlightSerializer(serializers.ModelSerializer):
    """Serializer público/autenticado para os cards fixados do perfil (post ou foto)."""

    id = serializers.UUIDField(read_only=True)
    image_url = serializers.SerializerMethodField()
    post = serializers.SerializerMethodField()

    class Meta:
        model = ProfileHighlight
        fields = ("id", "kind", "position", "caption", "image_url", "post", "created_at")
        read_only_fields = fields

    def get_image_url(self, obj) -> str | None:
        if obj.kind == ProfileHighlight.Kind.PHOTO and obj.image:
            return _build_protected_media_url(obj.image, self.context.get("request"))
        return None

    def get_post(self, obj):
        if obj.kind == ProfileHighlight.Kind.POST and obj.post is not None:
            return PostSerializer(obj.post, context=self.context).data
        return None
