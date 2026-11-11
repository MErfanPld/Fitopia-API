from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from django.conf import settings

from .auth import TICKET_TTL, make_ticket


class RealtimeTicketView(APIView):
    """ticket یک‌بار-مصرف‌نما (۶۰ثانیه) برای اتصال WebSocket؛ JWT هرگز در URL نمی‌آید."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "realtime_ticket"

    @extend_schema(
        request=None,
        responses=inline_serializer("RealtimeTicket", {
            "enabled": serializers.BooleanField(),
            "ticket": serializers.CharField(required=False), "expires_in": serializers.IntegerField(required=False),
            "url": serializers.CharField(required=False),
        }),
        summary="دریافت ticket اتصال WebSocket (wss://<host>/ws/user/?ticket=…)",
    )
    def post(self, request):
        if not getattr(settings, "REALTIME_ENABLED", False):
            # WebSocket روی این استقرار فعال نیست: کلاینت نباید تلاش به اتصال کند
            return Response({"enabled": False})
        return Response({"enabled": True, "ticket": make_ticket(request.user), "expires_in": TICKET_TTL, "url": "/ws/user/"})
