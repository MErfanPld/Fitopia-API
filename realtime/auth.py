"""
احراز هویت WebSocket.

مرورگر نمی‌تواند هدر Authorization بفرستد و قرار دادن JWT در URL در لاگ‌های Nginx می‌ماند؛
پس کلاینت ابتدا با REST (و JWT) یک **ticket کوتاه‌عمر (۶۰ ثانیه)** می‌گیرد:
    POST /api/realtime/ticket/  → {"ticket": "...", "expires_in": 60}
و سپس به wss://<host>/ws/user/?ticket=<ticket> وصل می‌شود.
کلاینت‌های غیرمرورگری می‌توانند به‌جای آن هدر `Authorization: Bearer <access>` بفرستند.
"""
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core import signing

TICKET_SALT = "fitopia.realtime.ticket"
TICKET_TTL = 60


def make_ticket(user) -> str:
    return signing.dumps({"uid": user.pk, "credential_version": user.credential_version}, salt=TICKET_SALT, compress=False)


def user_from_ticket(ticket: str):
    try:
        data = signing.loads(ticket, salt=TICKET_SALT, max_age=TICKET_TTL)
    except signing.BadSignature:
        return None
    return get_user_model().objects.filter(pk=data.get("uid"), is_active=True,
                                           credential_version=data.get("credential_version", 0)).first()


def user_from_access_token(raw: str):
    from rest_framework_simplejwt.exceptions import TokenError
    from rest_framework_simplejwt.tokens import AccessToken

    try:
        token = AccessToken(raw)
    except TokenError:
        return None
    return get_user_model().objects.filter(pk=token.get("user_id"), is_active=True,
                                           credential_version=token.get("credential_version", 0)).first()


@database_sync_to_async
def _resolve(scope):
    qs = parse_qs(scope.get("query_string", b"").decode())
    ticket = (qs.get("ticket") or [""])[0]
    if ticket:
        return user_from_ticket(ticket)
    headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return user_from_access_token(auth[7:].strip())
    return None


class TicketAuthMiddleware:
    """scope['user'] را از ticket یا Bearer می‌سازد؛ در غیر این صورت AnonymousUser."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        scope = dict(scope)
        user = await _resolve(scope)
        scope["user"] = user or AnonymousUser()
        return await self.app(scope, receive, send)


class OriginCheckMiddleware:
    """
    فقط Originهای مجاز (CORS_ALLOWED_ORIGINS). بدون هدر Origin (کلاینت غیرمرورگری) مجاز است
    ولی همچنان به احراز هویت نیاز دارد. Origin نامجاز ⇒ بستن اتصال (CSWSH).
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        origin = headers.get("origin")
        allowed = set(getattr(settings, "CORS_ALLOWED_ORIGINS", []) or [])
        if origin and origin not in allowed:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 4403})
                return
        return await self.app(scope, receive, send)
