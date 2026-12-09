"""
Views do feed: Seguindo, Explorar, Para Você, Feedback, Impressões e Transparência.
Contrato de resposta: {items: [{post_id, reason, cursor, explanation?}], next_cursor}
conforme docs/api/feed-contract.json.
"""

from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.serializers.feed import (
    FeedFeedbackCreateSerializer,
    FeedFeedbackReadSerializer,
    FeedImpressionBatchSerializer,
)
from core.services.feed import (
    clear_user_feed_history,
    delete_feed_feedback,
    enrich_feed_feedbacks_for_read,
    get_explore_feed,
    get_feed_transparency_payload,
    get_following_feed,
    get_for_you_feed,
    is_post_author_in_network,
    list_user_feed_feedbacks,
    record_feed_feedback,
    record_feed_impressions,
)
from core.throttles import FeedFeedbackRateThrottle, FeedImpressionsRateThrottle


class FollowingFeedView(APIView):
    """
    GET /api/feed/following/
    Feed cronológico dos usuários que o user atual segue.
    Parâmetro opcional: ?cursor=<uuid> para paginação.

    Resposta segue docs/api/feed-contract.json:
      {
        "items": [{"post_id": "...", "reason": "following", "cursor": "..."}],
        "next_cursor": "<uuid>" | null
      }
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        cursor = request.query_params.get("cursor")
        limit = 20
        try:
            posts = get_following_feed(user=request.user, cursor=cursor, limit=limit)
        except ValueError:
            return Response(
                {"detail": "Cursor de paginação inválido."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        post_list = list(posts)
        items = [
            {
                "post_id": str(p.id),
                "reason": "following",
                "cursor": str(p.id),
            }
            for p in post_list
        ]

        next_cursor = str(post_list[-1].id) if len(post_list) == limit else None
        return Response({"items": items, "next_cursor": next_cursor})


class ExploreFeedView(APIView):
    """
    GET /api/feed/explore/
    Posts públicos de qualquer autor, cronológico, sem bloqueados/silenciados.
    Parâmetro opcional: ?cursor=<uuid> para paginação.

    Resposta segue docs/api/feed-contract.json:
      {
        "items": [{"post_id": "...", "reason": "explore", "cursor": "..."}],
        "next_cursor": "<uuid>" | null
      }
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        cursor = request.query_params.get("cursor")
        hashtag = request.query_params.get("hashtag")
        limit = 20
        try:
            posts = get_explore_feed(
                user=request.user,
                cursor=cursor,
                limit=limit,
                hashtag=hashtag,
            )
        except ValueError:
            return Response(
                {"detail": "Cursor de Explorar inválido."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        post_list = list(posts)
        items = [
            {
                "post_id": str(p.id),
                "reason": "explore",
                "cursor": str(p.id),
            }
            for p in post_list
        ]

        next_cursor = str(post_list[-1].id) if len(post_list) == limit else None
        return Response({"items": items, "next_cursor": next_cursor})


class ForYouFeedView(APIView):
    """
    GET /api/feed/for-you/
    Feed algorítmico ético "Para Você" (ou cronológico no opt-out D1).
    Parâmetros opcionais: ?cursor=<sid>:<offset> (ou <uuid> em opt-out) e ?limit=<int>.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        cursor = request.query_params.get("cursor")
        raw_limit = request.query_params.get("limit")
        if raw_limit is None:
            limit = 20
        else:
            digits = raw_limit[1:] if raw_limit.startswith("-") else raw_limit
            if not (digits.isascii() and digits.isdigit()):
                return Response(
                    {"detail": "Parâmetro 'limit' inválido."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            limit = int(raw_limit)

        try:
            payload = get_for_you_feed(user=request.user, cursor=cursor, limit=limit)
        except ValueError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(payload, status=status.HTTP_200_OK)


class FeedFeedbackListCreateView(APIView):
    """
    GET  /api/feed/feedback/ -> Lista feedbacks explícitos do usuário autenticado.
    POST /api/feed/feedback/ -> Registra feedback explícito de forma idempotente.
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [FeedFeedbackRateThrottle]

    def get(self, request):
        feedbacks = list_user_feed_feedbacks(user=request.user)
        serializer = FeedFeedbackReadSerializer(feedbacks, many=True)
        return Response({"items": serializer.data}, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = FeedFeedbackCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            fb, created = record_feed_feedback(
                user=request.user,
                feedback_type=serializer.validated_data["feedback_type"],
                post_id=serializer.validated_data.get("post_id"),
                value=serializer.validated_data.get("value", ""),
            )
        except ValueError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        enrich_feed_feedbacks_for_read(user=request.user, feedbacks=[fb])
        payload = dict(FeedFeedbackReadSerializer(fb).data)
        payload["author_in_network"] = is_post_author_in_network(
            user=request.user,
            post=fb.post,
        )
        return Response(
            payload,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class FeedFeedbackDetailView(APIView):
    """
    DELETE /api/feed/feedback/<uuid:pk>/
    Remove feedback pertencente ao usuário autenticado (anti-IDOR: 404 para terceiros).
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [FeedFeedbackRateThrottle]

    def delete(self, request, pk):
        deleted = delete_feed_feedback(user=request.user, feedback_id=pk)
        if not deleted:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)


class FeedImpressionsView(APIView):
    """
    POST /api/feed/impressions/
    Registra lote de impressões (máx. 50) respeitando visibilidade e opt-out LGPD.
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [FeedImpressionsRateThrottle]

    def post(self, request):
        serializer = FeedImpressionBatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            recorded = record_feed_impressions(
                user=request.user,
                items=serializer.validated_data["items"],
            )
        except ValueError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response({"recorded": recorded}, status=status.HTTP_201_CREATED)


class FeedHistoryView(APIView):
    """
    DELETE /api/feed/history/
    Apaga exclusivamente o histórico de impressões e feedbacks do usuário autenticado (LGPD).
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [FeedFeedbackRateThrottle]

    def delete(self, request):
        clear_user_feed_history(user=request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class FeedTransparencyView(APIView):
    """
    GET /api/feed/transparency/
    Endpoint público (AllowAny) com parâmetros públicos do motor ético (Rev 3 §10).
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        return Response(get_feed_transparency_payload(), status=status.HTTP_200_OK)
