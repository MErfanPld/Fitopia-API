from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .auth import TICKET_TTL, make_ticket


class RealtimeTicketView(APIView):
    """ticket یک‌بار-مصرف‌نما (۶۰ثانیه) برای اتصال WebSocket؛ JWT هرگز در URL نمی‌آید."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "realtime_ticket"

    @extend_schema(
        request=None,
        responses=inline_serializer("RealtimeTicket", {
            "ticket": serializers.CharField(), "expires_in": serializers.IntegerField(),
            "url": serializers.CharField(),
        }),
        summary="دریافت ticket اتصال WebSocket (wss://<host>/ws/user/?ticket=…)",
    )
    def post(self, request):
        return Response({"ticket": make_ticket(request.user), "expires_in": TICKET_TTL, "url": "/ws/user/"})
