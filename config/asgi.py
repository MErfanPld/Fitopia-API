"""
ASGI: HTTP عادی (Django) + WebSocket (Channels).
اجرا (systemd/daphne):  daphne -b 127.0.0.1 -p 8001 config.asgi:application
HTTP همچنان می‌تواند با Gunicorn/WSGI سرو شود؛ فقط /ws/ باید به این پردازه برود (docs/REALTIME.md).
"""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

django_asgi_app = get_asgi_application()  # باید قبل از import routing ساخته شود

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402

from realtime.auth import OriginCheckMiddleware, TicketAuthMiddleware  # noqa: E402
from realtime.routing import websocket_urlpatterns  # noqa: E402

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": OriginCheckMiddleware(TicketAuthMiddleware(URLRouter(websocket_urlpatterns))),
})
