from channels.generic.websocket import AsyncJsonWebsocketConsumer
from channels.db import database_sync_to_async
from django.contrib.auth import get_user_model

from .events import build_message, user_group

CLOSE_UNAUTHENTICATED = 4401


class UserEventsConsumer(AsyncJsonWebsocketConsumer):
    """
    کانال شخصی: فقط گروه user.<id> خود کاربر احراز‌هویت‌شده. هیچ پارامتر کلاینتی (شناسه/گروه) پذیرفته نمی‌شود،
    پس اشتراک در کانال دیگران ممکن نیست. کلاینت فقط می‌تواند {"type":"ping"} بفرستد.
    """

    async def connect(self):
        user = self.scope.get("user")
        if not user or not user.is_authenticated:
            await self.close(code=CLOSE_UNAUTHENTICATED)
            return
        self.group = user_group(user.pk)
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()
        await self.send_json(build_message("connection.ready", {"user_id": user.pk}))

    async def disconnect(self, code):
        group = getattr(self, "group", None)
        if group:
            await self.channel_layer.group_discard(group, self.channel_name)

    @database_sync_to_async
    def _session_is_current(self):
        user = self.scope["user"]
        return get_user_model().objects.filter(pk=user.pk, is_active=True,
                                                credential_version=user.credential_version).exists()

    async def receive_json(self, content, **kwargs):
        if not await self._session_is_current():
            await self.close(code=CLOSE_UNAUTHENTICATED)
            return
        if isinstance(content, dict) and content.get("type") == "ping":
            await self.send_json(build_message("pong"))
        # سایر پیام‌ها نادیده گرفته می‌شود (کلاینت نمی‌تواند چیزی مشترک شود)

    async def realtime_event(self, message):
        if not await self._session_is_current():
            await self.close(code=CLOSE_UNAUTHENTICATED)
            return
        await self.send_json(message["payload"])
