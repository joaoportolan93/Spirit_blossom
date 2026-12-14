from django.contrib.auth import get_user_model
from django.http import Http404
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import PostLike
from core.serializers.posts import PostSerializer
from core.serializers.social import ProfileHighlightSerializer
from core.services.posts import list_profile_media_posts
from core.services.social import (
    list_profile_highlights,
    pin_profile_highlight,
    unpin_profile_highlight,
)
from core.utils.visibility import (
    can_view_likes_tab,
    can_view_profile,
    get_profile_counters,
    get_relationship_status,
    is_user_blocked,
    visible_posts_for,
)

User = get_user_model()


class ProfileDetailView(APIView):
    """
    GET /api/social/profile/<username>/
    Retorna perfil, contadores públicos, status de relacionamento e posts visíveis.
    Bloqueio bilateral retorna 404 indistinguível (ADR-N21 / ADR-N24).
    Conta privada sem seguimento ativo retorna perfil mínimo (200 OK)
    para permitir solicitação de follow.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, username):
        target = User.objects.filter(username__iexact=username).select_related("profile").first()
        if (
            not target
            or is_user_blocked(request.user, target)
            or not getattr(target, "is_valid_for_auth", True)
        ):
            raise Http404()

        profile = getattr(target, "profile", None)
        is_private = getattr(profile, "is_private", False)
        relationship = get_relationship_status(source_user=request.user, target_user=target)

        avatar_url = profile.avatar.url if profile and profile.avatar else None
        banner_url = profile.banner.url if profile and profile.banner else None
        created_dt = (
            profile.created_at if profile and getattr(profile, "created_at", None) else None
        ) or getattr(target, "date_joined", None)
        created_at = created_dt.isoformat() if created_dt else None
        show_likes_tab = getattr(profile, "show_likes_tab", True) if profile else True
        display_name = getattr(profile, "display_name", "") if profile else ""

        if not can_view_profile(request.user, target):
            return Response(
                {
                    "id": str(target.id),
                    "username": target.username,
                    "display_name": display_name,
                    "bio": "",
                    "avatar": avatar_url,
                    "banner": banner_url,
                    "created_at": created_at,
                    "is_private": True,
                    "show_likes_tab": show_likes_tab,
                    "posts_count": 0,
                    "followers_count": 0,
                    "following_count": 0,
                    **relationship,
                    "posts": [],
                    "highlights": [],
                },
                status=status.HTTP_200_OK,
            )

        counters = get_profile_counters(target_user=target, viewer=request.user)
        posts_qs = (
            visible_posts_for(request.user)
            .filter(author=target)
            .prefetch_related("media")
            .order_by("-id")[:20]
        )
        posts_data = PostSerializer(posts_qs, many=True, context={"request": request}).data
        highlights_qs = list_profile_highlights(viewer=request.user, target_user=target)
        highlights_data = ProfileHighlightSerializer(
            highlights_qs, many=True, context={"request": request}
        ).data

        return Response(
            {
                "id": str(target.id),
                "username": target.username,
                "display_name": display_name,
                "bio": getattr(profile, "bio", "") if profile else "",
                "avatar": avatar_url,
                "banner": banner_url,
                "created_at": created_at,
                "is_private": is_private,
                "show_likes_tab": show_likes_tab,
                **counters,
                **relationship,
                "posts": posts_data,
                "highlights": highlights_data,
            },
            status=status.HTTP_200_OK,
        )


class ProfileMediaView(APIView):
    """
    GET /api/social/profile/<username>/media/
    Lista publicações com mídia (imagens, vídeos ou anexos) visíveis ao usuário.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, username):
        target = User.objects.filter(username__iexact=username).select_related("profile").first()
        if (
            not target
            or is_user_blocked(request.user, target)
            or not getattr(target, "is_valid_for_auth", True)
        ):
            raise Http404()

        if not can_view_profile(request.user, target):
            return Response([], status=status.HTTP_200_OK)

        posts_qs = list_profile_media_posts(viewer=request.user, target_user=target, limit=20)
        posts_data = PostSerializer(posts_qs, many=True, context={"request": request}).data
        return Response(posts_data, status=status.HTTP_200_OK)


class ProfileLikesView(APIView):
    """
    GET /api/social/profile/<username>/likes/
    Retorna publicações curtidas pelo usuário (respeitando show_likes_tab e visibilidade).
    Dono da conta vê sempre. Visitante é bloqueado (403) se show_likes_tab=False (Onda 5).
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, username):
        target = User.objects.filter(username__iexact=username).select_related("profile").first()
        if (
            not target
            or is_user_blocked(request.user, target)
            or not getattr(target, "is_valid_for_auth", True)
        ):
            raise Http404()

        if not can_view_likes_tab(request.user, target):
            return Response(
                {"detail": "Aba de curtidas indisponível."},
                status=status.HTTP_403_FORBIDDEN,
            )

        liked_post_ids = PostLike.objects.filter(user=target).values_list("post_id", flat=True)
        posts_qs = (
            visible_posts_for(request.user)
            .filter(id__in=liked_post_ids)
            .prefetch_related("media")
            .order_by("-id")[:20]
        )
        posts_data = PostSerializer(posts_qs, many=True, context={"request": request}).data
        return Response(posts_data, status=status.HTTP_200_OK)


class ProfileHighlightListCreateView(APIView):
    """POST /api/social/highlights/ — Fixa post próprio ou foto avulsa (máx. 5)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        kind = request.data.get("kind", "")
        post_id = request.data.get("post_id")
        image_file = request.FILES.get("image")
        caption = request.data.get("caption", "")

        try:
            highlight = pin_profile_highlight(
                user=request.user,
                kind=kind,
                post_id=post_id,
                image_file=image_file,
                caption=caption,
            )
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            ProfileHighlightSerializer(highlight, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class ProfileHighlightDetailView(APIView):
    """DELETE /api/social/highlights/<pk>/ — Desafixa card do perfil do usuário."""

    permission_classes = [IsAuthenticated]

    def delete(self, request, pk):
        if not unpin_profile_highlight(user=request.user, highlight_id=pk):
            return Response(
                {"detail": "Destaque não encontrado."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)
