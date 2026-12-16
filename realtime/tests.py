import asyncio
from datetime import timedelta
from io import StringIO
from unittest import mock

from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from django.core.cache import cache
from django.core.management import call_command
from django.db import transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from config.asgi import application
from gym.models import Gym, Sport, SportCategory
from gym_panel.models import GymStaffAccess
from realtime import auth as rt_auth
from realtime import events
from subscriptions.models import Plan, UserSubscription
from tokens.models import GymToken
from users.models import User

PWD = "StrongPass123"


def sync(fn):
    return database_sync_to_async(fn)()


def mk_user(phone, **kw):
    return User.objects.create_user(phone_number=phone, password=PWD, gender="male", **kw)


class RealtimeBase(TransactionTestCase):
    def setUp(self):
        cache.clear()
        self.user = mk_user("09240000001")
        self.other = mk_user("09240000002")
        self.owner = mk_user("09240000003", is_staff_user=True)
        self.gym = Gym.objects.create(name="G", address="a", phone="1", latitude=1, longitude=1)
        GymStaffAccess.objects.create(user=self.owner, gym=self.gym, role="owner")
        self.plan = Plan.objects.create(name="P", price=0, duration_days=30, token_count=3)
        self.plan.gyms.add(self.gym)
        self.sport = Sport.objects.create(
            name="بدنسازی", category=SportCategory.objects.create(title="ورزش", slug="sport"),
        )
        for gym in self.plan.gyms.all():
            gym.sports.add(self.sport)
            self.plan.sport_access.create(gym=gym, sport=self.sport)
        self.sub = UserSubscription(user=self.user, plan=self.plan, paid_amount=0)
        self.sub.save()

    async def connect(self, user, headers=None, path=None, origin=None):
        ticket = rt_auth.make_ticket(user)
        hdrs = list(headers or [])
        if origin:
            hdrs.append((b"origin", origin.encode()))
        comm = WebsocketCommunicator(application, path or f"/ws/user/?ticket={ticket}", headers=hdrs)
        ok, code = await comm.connect()
        return comm, ok, code

    async def recv_event(self, comm, name, timeout=2):
        """رویدادهای دیگر را رد می‌کند تا name برسد."""
        for _ in range(10):
            msg = await comm.receive_json_from(timeout=timeout)
            if msg["event"] == name:
                return msg
        raise AssertionError(f"event {name} not received")

    @staticmethod
    def api(user):
        c = APIClient(); c.force_authenticate(user); return c


class ConnectionAndAuthTests(RealtimeBase):
    async def test_authorized_connection_receives_ready(self):
        comm, ok, _ = await self.connect(self.user)
        self.assertTrue(ok)
        msg = await comm.receive_json_from()
        self.assertEqual((msg["v"], msg["event"], msg["data"]["user_id"]), (1, "connection.ready", self.user.id))
        await comm.send_json_to({"type": "ping"})
        self.assertEqual((await comm.receive_json_from())["event"], "pong")
        await comm.disconnect()

    async def test_unauthenticated_is_rejected(self):
        for path in ("/ws/user/", "/ws/user/?ticket=garbage", "/ws/user/?ticket="):
            comm = WebsocketCommunicator(application, path)
            ok, code = await comm.connect()
            self.assertFalse(ok, path)
            self.assertEqual(code, 4401)

    async def test_expired_ticket_rejected(self):
        ticket = rt_auth.make_ticket(self.user)
        with mock.patch.object(rt_auth, "TICKET_TTL", -1):
            comm = WebsocketCommunicator(application, f"/ws/user/?ticket={ticket}")
            ok, code = await comm.connect()
        self.assertFalse(ok)

    async def test_inactive_user_ticket_rejected(self):
        ticket = rt_auth.make_ticket(self.user)
        await sync(lambda: User.objects.filter(pk=self.user.pk).update(is_active=False))
        comm = WebsocketCommunicator(application, f"/ws/user/?ticket={ticket}")
        ok, _ = await comm.connect()
        self.assertFalse(ok)

    async def test_bearer_header_works_and_refresh_token_does_not(self):
        access = await sync(lambda: str(AccessToken.for_user(self.user)))
        comm = WebsocketCommunicator(application, "/ws/user/", headers=[(b"authorization", f"Bearer {access}".encode())])
        ok, _ = await comm.connect()
        self.assertTrue(ok)
        await comm.disconnect()
        from rest_framework_simplejwt.tokens import RefreshToken
        refresh = await sync(lambda: str(RefreshToken.for_user(self.user)))
        comm = WebsocketCommunicator(application, "/ws/user/", headers=[(b"authorization", f"Bearer {refresh}".encode())])
        ok, _ = await comm.connect()
        self.assertFalse(ok)

    @override_settings(CORS_ALLOWED_ORIGINS=["https://app.fitopia-app.com"])
    async def test_cross_site_origin_rejected_allowed_origin_ok(self):
        _, ok, code = await self.connect(self.user, origin="https://evil.example")
        self.assertFalse(ok)
        comm, ok, _ = await self.connect(self.user, origin="https://app.fitopia-app.com")
        self.assertTrue(ok)
        await comm.disconnect()

    async def test_client_cannot_subscribe_to_other_users_or_groups(self):
        comm, ok, _ = await self.connect(self.user)
        await comm.receive_json_from()
        await comm.send_json_to({"type": "subscribe", "group": f"user.{self.other.id}", "user_id": self.other.id})
        await sync(lambda: events.publish(self.other.id, events.SUBSCRIPTION_UPDATED, {"reason": "x"}))
        self.assertTrue(await comm.receive_nothing(timeout=0.3))
        await comm.disconnect()

    async def test_ticket_endpoint_requires_auth_and_returns_working_ticket(self):
        self.assertEqual((await sync(lambda: APIClient().post("/api/realtime/ticket/"))).status_code, 401)
        r = await sync(lambda: self.api(self.user).post("/api/realtime/ticket/"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["expires_in"], 60)
        comm = WebsocketCommunicator(application, f"/ws/user/?ticket={r.data['ticket']}")
        ok, _ = await comm.connect()
        self.assertTrue(ok)
        await comm.disconnect()


class EventFlowTests(RealtimeBase):
    async def test_user_isolation(self):
        a, _, _ = await self.connect(self.user)
        b, _, _ = await self.connect(self.other)
        await a.receive_json_from(); await b.receive_json_from()
        await sync(lambda: events.publish(self.user.id, events.SUBSCRIPTION_UPDATED, {"reason": "t"}))
        msg = await a.receive_json_from()
        self.assertEqual(msg["event"], "subscription.updated")
        self.assertTrue(await b.receive_nothing(timeout=0.3))
        await a.disconnect(); await b.disconnect()

    async def test_token_created_event_via_rest(self):
        comm, _, _ = await self.connect(self.user)
        await comm.receive_json_from()
        r = await sync(lambda: self.api(self.user).post("/api/tokens/request/", {"gym_id": self.gym.id}, format="json"))
        self.assertEqual(r.status_code, 201)
        msg = await self.recv_event(comm, "token.created")
        self.assertEqual((msg["data"]["gym_id"], msg["data"]["status"]), (self.gym.id, "active"))
        self.assertEqual(msg["data"]["token_id"], r.data["id"])
        self.assertNotIn("token_code", msg["data"])  # کد در رویداد نیست
        self.assertNotIn(r.data["token_code"], str(msg))
        await comm.disconnect()

    async def test_approval_deducts_credit_and_starts_cooldown_and_db_is_consistent(self):
        token = await sync(lambda: GymToken.objects.create(subscription=self.sub, gym=self.gym))
        comm, _, _ = await self.connect(self.user)
        await comm.receive_json_from()
        r = await sync(lambda: self.api(self.owner).post(
            f"/api/gym-panel/gyms/{self.gym.id}/tokens/admit/", {"sport_id": self.sport.pk, "token_code": token.token_code}, format="json"))
        self.assertEqual(r.status_code, 200, r.data)
        appr = await self.recv_event(comm, "token.approved")
        cred = await self.recv_event(comm, "credits.updated")
        acc = await self.recv_event(comm, "access.changed")
        self.assertEqual((appr["data"]["status"], appr["data"]["token_id"]), ("used", token.pk))
        self.assertEqual((cred["data"]["tokens_total"], cred["data"]["tokens_used"], cred["data"]["tokens_remaining"]), (3, 1, 2))
        self.assertEqual(cred["data"]["reason"], "token_approved")
        self.assertFalse(acc["data"]["can_request_token"])
        self.assertIsNotNone(acc["data"]["cooldown_until"])
        # DB قبل از رویداد به‌روز شده بود
        t = await sync(lambda: GymToken.objects.get(pk=token.pk))
        s = await sync(lambda: UserSubscription.objects.get(pk=self.sub.pk))
        self.assertEqual((t.status, s.tokens_used), ("used", 1))
        await comm.disconnect()

    async def test_rejection_event_when_admit_not_eligible_and_no_credit_deducted(self):
        token = await sync(lambda: GymToken.objects.create(subscription=self.sub, gym=self.gym))
        await sync(lambda: UserSubscription.objects.filter(pk=self.sub.pk).update(tokens_used=3))  # اعتبار تمام
        comm, _, _ = await self.connect(self.user)
        await comm.receive_json_from()
        r = await sync(lambda: self.api(self.owner).post(
            f"/api/gym-panel/gyms/{self.gym.id}/tokens/admit/", {"sport_id": self.sport.pk, "token_code": token.token_code}, format="json"))
        self.assertEqual(r.status_code, 400)
        msg = await self.recv_event(comm, "token.rejected")
        self.assertEqual((msg["data"]["token_id"], msg["data"]["reason"]), (token.pk, "not_eligible"))
        s = await sync(lambda: UserSubscription.objects.get(pk=self.sub.pk))
        self.assertEqual(s.tokens_used, 3)
        await comm.disconnect()

    async def test_expiry_events_from_command_and_method(self):
        t1 = await sync(lambda: GymToken.objects.create(subscription=self.sub, gym=self.gym))
        await sync(lambda: GymToken.objects.filter(pk=t1.pk).update(valid_until=timezone.now() - timedelta(minutes=1)))
        comm, _, _ = await self.connect(self.user)
        await comm.receive_json_from()
        await sync(lambda: call_command("expire_gym_tokens", stdout=StringIO()))
        msg = await self.recv_event(comm, "token.expired")
        self.assertEqual((msg["data"]["token_id"], msg["data"]["reason"]), (t1.pk, "timeout"))
        t2 = await sync(lambda: GymToken.objects.create(subscription=self.sub, gym=self.gym))
        await sync(lambda: GymToken.objects.get(pk=t2.pk).expire())
        msg = await self.recv_event(comm, "token.expired")
        self.assertEqual(msg["data"]["token_id"], t2.pk)
        await comm.disconnect()

    async def test_free_purchase_pushes_subscription_credits_and_access(self):
        plan2 = await sync(lambda: Plan.objects.create(name="F2", price=0, duration_days=7, token_count=2))
        comm, _, _ = await self.connect(self.other)
        await comm.receive_json_from()
        r = await sync(lambda: self.api(self.other).post("/api/subscriptions/purchase/", {"plan_id": plan2.id}, format="json"))
        self.assertEqual(r.status_code, 201)
        sub_ev = await self.recv_event(comm, "subscription.updated")
        cred = await self.recv_event(comm, "credits.updated")
        acc = await self.recv_event(comm, "access.changed")
        self.assertEqual(sub_ev["data"]["reason"], "purchase")
        self.assertEqual((cred["data"]["tokens_total"], cred["data"]["tokens_remaining"]), (2, 2))
        self.assertTrue(acc["data"]["can_request_token"])
        await comm.disconnect()

    async def test_subscription_expiry_pushes_event(self):
        comm, _, _ = await self.connect(self.user)
        await comm.receive_json_from()
        await sync(lambda: UserSubscription.objects.get(pk=self.sub.pk).expire())
        msg = await self.recv_event(comm, "subscription.updated")
        self.assertEqual(msg["data"]["reason"], "expired")
        acc = await self.recv_event(comm, "access.changed")
        self.assertFalse(acc["data"]["can_request_token"])
        await comm.disconnect()

    async def test_no_event_for_rolled_back_transaction(self):
        comm, _, _ = await self.connect(self.user)
        await comm.receive_json_from()

        def rollback():
            try:
                with transaction.atomic():
                    events.publish(self.user.id, events.SUBSCRIPTION_UPDATED, {"reason": "ghost"})
                    raise RuntimeError("boom")
            except RuntimeError:
                pass

        await sync(rollback)
        self.assertTrue(await comm.receive_nothing(timeout=0.4))
        await comm.disconnect()

    async def test_event_sent_only_after_commit(self):
        comm, _, _ = await self.connect(self.user)
        await comm.receive_json_from()
        seen_before_commit = []

        def inside():
            with transaction.atomic():
                events.publish(self.user.id, events.SUBSCRIPTION_UPDATED, {"reason": "late"})
                seen_before_commit.append(True)

        await sync(inside)
        msg = await comm.receive_json_from()
        self.assertEqual(msg["data"]["reason"], "late")
        await comm.disconnect()

    async def test_disconnect_cleans_group_and_publish_after_disconnect_is_safe(self):
        comm, _, _ = await self.connect(self.user)
        await comm.receive_json_from()
        await comm.disconnect()
        await sync(lambda: events.publish(self.user.id, events.TOKEN_EXPIRED, {"x": 1}))  # بدون استثنا
        layer = get_channel_layer()
        self.assertFalse(layer.groups.get(events.user_group(self.user.id)))

    async def test_publish_survives_channel_layer_failure(self):
        class Broken:
            async def group_send(self, *a, **k):
                raise ConnectionError("redis down")
        with mock.patch("realtime.events.get_channel_layer", return_value=Broken()):
            await sync(lambda: events.publish(self.user.id, events.TOKEN_CREATED, {}))  # نباید استثنا بدهد

    async def test_payloads_never_contain_sensitive_fields(self):
        comm, _, _ = await self.connect(self.user)
        await comm.receive_json_from()
        token = await sync(lambda: GymToken.objects.create(subscription=self.sub, gym=self.gym))
        await sync(lambda: self.api(self.owner).post(
            f"/api/gym-panel/gyms/{self.gym.id}/tokens/admit/", {"sport_id": self.sport.pk, "token_code": token.token_code}, format="json"))
        blob = ""
        for _ in range(3):
            blob += str(await comm.receive_json_from())
        for secret in (token.token_code, "phone", "password", "qr_code"):
            self.assertNotIn(secret, blob)
        await comm.disconnect()


from django.test import TestCase as _TC, override_settings as _ov
from rest_framework.test import APIClient as _C


class RealtimeEnabledFlagTests(_TC):
    def setUp(self):
        from users.models import User
        self.c = _C(); self.c.force_authenticate(User.objects.create_user(phone_number="09260000001", password="StrongPass123", gender="male"))

    @_ov(REALTIME_ENABLED=False)
    def test_disabled_returns_no_ticket(self):
        r = self.c.post("/api/realtime/ticket/")
        self.assertEqual((r.status_code, r.data), (200, {"enabled": False}))

    @_ov(REALTIME_ENABLED=True)
    def test_enabled_returns_ticket(self):
        r = self.c.post("/api/realtime/ticket/")
        self.assertTrue(r.data["enabled"]); self.assertIn("ticket", r.data)
