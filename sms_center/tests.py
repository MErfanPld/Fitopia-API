from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone
from gym.models import Gym, GymCoach
from gym_panel.models import GymStaffAccess

from sms_center import gateways, services
from sms_center.models import Campaign, Recipient, Preference, PreferenceEvent


def fake_backend(phone, message):
    return "test-only"


@override_settings(DEBUG=True, SMS_CENTER_ENABLED=True, SMS_CENTER_BACKEND="sms_center.tests.fake_backend")
class SMSCenterTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(phone_number="09120000000", password="test-pass")
        self.staff = User.objects.create_user(phone_number="09120000001", gender="male", is_staff=True)
        self.owner = User.objects.create_user(phone_number="09120000002", gender="male", is_staff_user=True)
        self.employee = User.objects.create_user(phone_number="09120000003", gender="male", is_staff_user=True)
        self.athlete = User.objects.create_user(phone_number="09120000004", gender="female", full_name="ورزشکار نمونه")
        self.coach = User.objects.create_user(phone_number="09120000005", gender="female")
        self.inactive = User.objects.create_user(phone_number="09120000006", gender="male", is_active=False)
        self.bad_phone = User.objects.create_user(username="empty", gender="male")
        self.gym = Gym.objects.create(name="باشگاه نمونه", address="نمونه", phone="+989120000002", latitude=35, longitude=51)
        GymStaffAccess.objects.create(user=self.owner, gym=self.gym, role="owner")
        GymStaffAccess.objects.create(user=self.employee, gym=self.gym, role="accountant")
        GymCoach.objects.create(user=self.coach, gym=self.gym, full_name="مربی", specialty="ورزش")
        self.client.force_login(self.admin)

    def draft(self, audience="gym", target=None, message="اطلاع رسانی آزمایشی", promotional="0"):
        result = self.client.post(reverse("sms_center:index"), data={"audience":audience, "target":target or "", "message":message,"promotional":promotional})
        self.assertEqual(result.status_code,302)
        return Campaign.objects.latest("pk")

    def confirm(self, campaign):
        return self.client.post(reverse("sms_center:confirm",args=[campaign.pk]), {"confirm":"yes"})

    def test_preview_counts_secure_search_and_role_groups(self):
        self.assertContains(self.client.get(reverse("sms_center:index")), "مرکز پیامک")
        result = self.client.get(reverse("sms_center:lookup"), {"kind":"user","q":"نمونه"})
        self.assertEqual(result.json()["results"][0]["id"], self.athlete.pk)
        categories = {
            "owners": {"09120000002"}, "staff":{"09120000003"}, "coaches":{"09120000005"},
            "users":{"09120000004"}, "admins":{"09120000000","09120000001"},
        }
        for kind, expected in categories.items():
            c = self.draft(kind)
            self.assertEqual(set(c.recipients.values_list("phone",flat=True)),expected)
        campaign = self.draft("gym", self.gym.pk)
        self.assertEqual(campaign.recipients.count(),1)  # duplicate primary/owner normalization
        self.assertEqual(campaign.excluded_count,1)
        self.assertEqual(campaign.state, Campaign.State.DRAFT)
        self.assertContains(self.client.get(reverse("sms_center:detail",args=[campaign.pk])), "0912***0002")
        c = self.draft("all")
        self.assertEqual(c.recipients.count(),6)

    def test_dual_role_subscriber_can_receive_athlete_announcements(self):
        from subscriptions.models import Plan, UserSubscription
        plan = Plan.objects.create(name="Dual role", price=100, duration_days=30, token_count=2)
        UserSubscription.objects.create(user=self.owner, plan=plan, paid_amount=100)
        campaign = self.draft("users")
        self.assertIn(self.owner.phone_number, set(campaign.recipients.values_list("phone", flat=True)))

    def test_confirmation_csrf_method_and_permissions(self):
        campaign=self.draft("user",self.athlete.pk)
        path=reverse("sms_center:confirm",args=[campaign.pk])
        self.assertEqual(self.client.get(path).status_code,405)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("sms_center:index")).status_code,403)
        self.assertEqual(self.client.post(path,{"confirm":"yes"}).status_code,403)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("sms_center:lookup")).status_code,403)
        client=Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(path,{"confirm":"yes"}).status_code,403)
        self.client.force_login(self.admin)
        self.client.post(path,{})
        campaign.refresh_from_db()
        self.assertEqual(campaign.state,Campaign.State.DRAFT)
        with patch("sms_center.gateways.send") as sender:
            self.confirm(campaign)
            self.confirm(campaign)
            sender.assert_not_called()
        campaign.refresh_from_db()
        self.assertEqual(campaign.state,Campaign.State.QUEUED)
        self.assertEqual(campaign.confirmed_by,self.admin)

    def test_worker_idempotent_failures_and_suppression(self):
        campaign=self.draft("all")
        self.confirm(campaign)
        Preference.objects.create(phone=self.athlete.phone_number,state=Preference.State.BLOCKED)
        def external(phone,message):
            if phone == self.staff.phone_number:
                raise gateways.Rejected("rejected")
            if phone == self.owner.phone_number:
                raise TimeoutError("secret")
            return "accepted-123"
        with patch("sms_center.gateways.send",side_effect=external) as sender:
            self.assertEqual(services.process_queue(50),6)
            self.assertEqual(services.process_queue(50),0)
            self.assertEqual(sender.call_count,5)
        campaign.refresh_from_db()
        self.assertEqual(campaign.state,Campaign.State.DONE)
        statuses=dict(campaign.recipients.values_list("phone","state"))
        self.assertEqual(statuses[self.athlete.phone_number],"suppressed")
        self.assertEqual(statuses[self.staff.phone_number],"failed")
        self.assertEqual(statuses[self.owner.phone_number],"unknown")
        self.assertEqual(campaign.recipients.filter(state="accepted").count(),3)
        self.assertNotContains(self.client.get(reverse("sms_center:detail",args=[campaign.pk])),"secret")

    def test_marketing_requires_actual_preference_and_audit(self):
        url=reverse("sms_center:preferences")
        self.assertEqual(self.client.post(url,{"phone":self.athlete.phone_number,"state":"consented","reason":"رضایت ثبت شده"}).status_code,302)
        self.assertEqual(PreferenceEvent.objects.count(),1)
        c=self.draft("all",promotional="1")
        self.assertEqual(list(c.recipients.values_list("phone",flat=True)),[self.athlete.phone_number])
        self.confirm(c)
        self.client.post(url,{"phone":self.athlete.phone_number,"state":"blocked","reason":"لغو رضایت"})
        with patch("sms_center.gateways.send") as sender:
            services.process_queue()
            sender.assert_not_called()
        self.assertEqual(c.recipients.get().state,"suppressed")

    def test_duplicate_campaign_and_expired_draft(self):
        c=self.draft("user",self.athlete.pk)
        self.confirm(c)
        duplicate=self.draft("user",self.athlete.pk)
        self.confirm(duplicate)
        duplicate.refresh_from_db()
        self.assertEqual(duplicate.state,"draft")
        expired=self.draft("user",self.owner.pk,message="متن جدید")
        Campaign.objects.filter(pk=expired.pk).update(created_at=timezone.now()-timedelta(minutes=31))
        self.confirm(expired)
        expired.refresh_from_db()
        self.assertEqual(expired.state,"draft")

    @override_settings(SMS_CENTER_ENABLED=False)
    def test_unconfigured_never_sends_or_queues(self):
        c=self.draft("user",self.owner.pk)
        self.confirm(c)
        c.refresh_from_db()
        self.assertEqual(c.state,"draft")
        self.assertEqual(services.process_queue(),0)

    def test_crashed_worker_unknown(self):
        c=self.draft("user",self.owner.pk)
        self.confirm(c)
        c.recipients.update(state="sending",attempted_at=timezone.now()-timedelta(hours=2))
        with patch("sms_center.gateways.send") as sender:
            services.process_queue()
            sender.assert_not_called()
        self.assertEqual(c.recipients.get().state,"unknown")

    @override_settings(SMS_CENTER_BACKEND="melipayamak",MELIPAYAMAK_API_KEY="test",MELIPAYAMAK_FROM="test")
    def test_provider_rejection_and_success(self):
        with patch("sms_center.gateways._post",return_value={"recId":123}):
            self.assertEqual(gateways.send("09120000000","test"),"123")
        with patch("sms_center.gateways._post",return_value={"status":"ناموفق","recId":-1}):
            with self.assertRaises(gateways.Rejected):
                gateways.send("09120000000","test")
        with patch("sms_center.gateways._post",return_value={"status":"ناموفق"}):
            with self.assertRaises(gateways.Uncertain):
                gateways.send("09120000000","test")

    def test_stop_queue_only_pending(self):
        c=self.draft("all")
        self.confirm(c)
        c.recipients.filter(phone=self.owner.phone_number).update(state="accepted")
        c.recipients.filter(phone=self.staff.phone_number).update(state="sending",attempted_at=timezone.now())
        self.client.post(reverse("sms_center:stop_queue",args=[c.pk]), {"confirm":"yes"})
        c.refresh_from_db()
        self.assertEqual(c.cancelled_by,self.admin)
        self.assertEqual(c.recipients.filter(state="cancelled").count(),4)
        self.assertEqual(c.recipients.get(phone=self.owner.phone_number).state,"accepted")
        self.assertEqual(c.recipients.get(phone=self.staff.phone_number).state,"sending")
        with patch("sms_center.gateways.send") as sender:
            services.process_queue()
            sender.assert_not_called()

    @override_settings(SMS_CENTER_BACKEND="ippanel",SMS_CENTER_IPPANEL_TOKEN="test-token",SMS_CENTER_IPPANEL_FROM="+983000505")
    def test_ippanel_documented_request_response(self):
        with patch("sms_center.gateways._post",return_value={"data":{"message_outbox_ids":[1234]},"meta":{"status":True}}) as mock:
            self.assertEqual(gateways.send("09120000000","متن تست"),"1234")
            self.assertEqual(mock.call_args.args[1]["params"],{"recipients":["+989120000000"]})
            self.assertEqual(mock.call_args.args[2],{"Authorization":"test-token"})
        with patch("sms_center.gateways._post",return_value={"meta":{"status":False}}):
            with self.assertRaises(gateways.Rejected):
                gateways.send("09120000000","test")
        with patch("sms_center.gateways._post",return_value={"meta":{"status":True},"data":{"message_outbox_ids":[]}}):
            with self.assertRaises(gateways.Uncertain):
                gateways.send("09120000000","test")

    def test_prefill_is_get_only_and_read_only(self):
        result=self.client.get(reverse("sms_center:index"),{"audience":"user","target":self.athlete.pk})
        self.assertContains(result, "ورزشکار نمونه")
        self.assertEqual(result.context["form"].initial["target"],self.athlete.pk)
        self.assertEqual(Campaign.objects.count(),0)
        result=self.client.get(reverse("sms_center:index"),{"audience":"user","target":self.inactive.pk})
        self.assertEqual(result.context["form"].initial,{})
