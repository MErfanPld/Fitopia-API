from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from gym.models import Gym, GymCoach
from gym_panel.coach_models import CoachStudent
from gym_panel.models import GymStaffAccess
from users.models import User

from .models import CoachMessage, CoachPlan, CoachPlanPayment, CoachProfile, WorkoutTemplate


def mkuser(phone, staff=False):
    return User.objects.create_user(phone_number=phone, password="StrongPass123", gender="male", is_staff_user=staff, full_name="کاربر " + phone[-2:])


class OnboardingAndLimitTests(TestCase):
    def setUp(self):
        self.u = mkuser("09330000001")
        self.c = APIClient(); self.c.force_authenticate(self.u)

    def test_independent_coach_onboarding_hidden_studio_and_free_limit(self):
        r = self.c.post("/api/coach-panel/onboard/", {"full_name": "رضا مربی", "specialty": "بدنسازی", "city": "تهران", "handle": "Reza_Fit"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["handle"], "reza_fit")
        gym_id = r.data["gym_id"]
        self.assertEqual(Gym.objects.get(pk=gym_id).kind, "coach_studio")
        self.assertNotIn(gym_id, [g.id for g in Gym.objects.public()])
        self.u.refresh_from_db()
        self.assertTrue(self.u.is_staff_user)
        self.assertEqual([g["id"] for g in self.c.get("/api/coach-panel/my-gyms/").data], [gym_id])
        # second call is idempotent
        self.assertEqual(self.c.post("/api/coach-panel/onboard/", {"full_name": "رضا مربی"}, format="json").status_code, 200)
        # free plan: 2 active students
        url = f"/api/coach-panel/gyms/{gym_id}/students/"
        for i in range(2):
            self.assertEqual(self.c.post(url, {"full_name": f"شاگرد {i}"}, format="json").status_code, 201)
        r = self.c.post(url, {"full_name": "سوم"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["code"], "student_limit")
        b = self.c.get("/api/coach-panel/billing/").data
        self.assertEqual((b["students_used"], b["student_limit"], b["plan"]["code"]), (2, 2, "free"))
        # deactivating frees a seat; reactivating over the limit is blocked
        first = CoachStudent.objects.filter(coach__user=self.u).first()
        self.c.patch(f"{url}{first.id}/", {"is_active": False}, format="json")
        self.assertEqual(self.c.post(url, {"full_name": "سوم"}, format="json").status_code, 201)
        self.assertEqual(self.c.patch(f"{url}{first.id}/", {"is_active": True}, format="json").status_code, 400)

    def test_handle_validation(self):
        self.assertFalse(self.c.get("/api/coach-panel/handle-check/?handle=ab").data["available"])
        self.assertFalse(self.c.get("/api/coach-panel/handle-check/?handle=admin").data["available"])
        self.assertTrue(self.c.get("/api/coach-panel/handle-check/?handle=new_coach").data["available"])


@override_settings(PAYMENT_MODE="test")
class PlanPurchaseTests(TestCase):
    def setUp(self):
        self.u = mkuser("09330000002")
        self.c = APIClient(); self.c.force_authenticate(self.u)
        self.c.post("/api/coach-panel/onboard/", {"full_name": "مربی خرید"}, format="json")
        self.pro = CoachPlan.objects.get(code="pro")
        self.pro.price, self.pro.is_active = 490000, True
        self.pro.save()

    def test_purchase_requires_server_verification(self):
        r = self.c.post("/api/coach-panel/billing/purchase/", {"plan_id": self.pro.id}, format="json")
        self.assertEqual(r.status_code, 202, r.data)
        pid = r.data["payment_id"]
        self.assertEqual(self.c.get("/api/coach-panel/billing/").data["plan"]["code"], "free")
        r = self.c.post(f"/api/coach-panel/billing/payments/{pid}/test-complete/", {"action": "approve"}, format="json")
        self.assertEqual(r.data["status"], "paid")
        b = self.c.get("/api/coach-panel/billing/").data
        self.assertEqual((b["plan"]["code"], b["student_limit"]), ("pro", 40))
        # someone else cannot read or complete it
        o = APIClient(); o.force_authenticate(mkuser("09330000003"))
        self.assertEqual(o.get(f"/api/coach-panel/billing/payments/{pid}/").status_code, 404)

    def test_paid_plan_only_allows_selected_features(self):
        self.pro.features = ["برنامهٔ تمرینی"]
        self.pro.save(update_fields=["features"])
        payment = self.c.post("/api/coach-panel/billing/purchase/", {"plan_id": self.pro.id}, format="json")
        self.c.post(f"/api/coach-panel/billing/payments/{payment.data['payment_id']}/test-complete/", {"action": "approve"}, format="json")
        gym_id = self.c.get("/api/coach-panel/my-gyms/").data[0]["id"]
        denied = self.c.get(f"/api/coach-panel/gyms/{gym_id}/finance/summary/")
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.data["code"], "feature_unavailable")
        self.assertEqual(self.c.get(f"/api/gym-panel/coach/gyms/{gym_id}/training/").status_code, 200)
        self.assertEqual(self.c.get("/api/coach-panel/billing/").status_code, 200)

    def test_failed_and_free_purchases(self):
        pid = self.c.post("/api/coach-panel/billing/purchase/", {"plan_id": self.pro.id}, format="json").data["payment_id"]
        self.assertEqual(self.c.post(f"/api/coach-panel/billing/payments/{pid}/test-complete/", {"action": "fail"}, format="json").data["status"], "failed")
        free = CoachPlan.objects.get(code="free")
        self.assertEqual(self.c.post("/api/coach-panel/billing/purchase/", {"plan_id": free.id}, format="json").status_code, 400)
        self.assertEqual(CoachPlanPayment.objects.filter(status="paid").count(), 0)

    @override_settings(PAYMENT_MODE="production", PAYMENT_PROVIDER="")
    def test_no_gateway_means_no_purchase(self):
        self.assertEqual(self.c.post("/api/coach-panel/billing/purchase/", {"plan_id": self.pro.id}, format="json").status_code, 503)


class ChatHistoryAndDirectoryTests(TestCase):
    def setUp(self):
        self.gym = Gym.objects.create(name="الف", address="a", phone="1", latitude=35.7, longitude=51.4)
        self.cu = mkuser("09330000010", staff=True)
        self.coach = GymCoach.objects.create(gym=self.gym, user=self.cu, full_name="مربی چت", specialty="", is_active=True)
        self.su = mkuser("09330000011")
        self.st = CoachStudent.objects.create(coach=self.coach, gym=self.gym, full_name="شاگرد چت", fitopia_user=self.su)
        self.c = APIClient(); self.c.force_authenticate(self.cu)
        self.s = APIClient(); self.s.force_authenticate(self.su)
        self.B = f"/api/coach-panel/gyms/{self.gym.id}/"

    def test_chat_both_sides_unread_and_isolation(self):
        self.assertEqual(self.c.post(self.B + f"chats/{self.st.id}/messages/", {"text": " "}, format="json").status_code, 400)
        self.c.post(self.B + f"chats/{self.st.id}/messages/", {"text": "سلام، برنامه آماده است"}, format="json")
        mine = self.s.get("/api/my-coach-chats/").data
        self.assertEqual((mine[0]["coach_name"], mine[0]["unread"]), ("مربی چت", 1))
        self.assertEqual(self.s.get(f"/api/my-coach-chats/{self.st.id}/messages/").data[0]["text"], "سلام، برنامه آماده است")
        self.s.post(f"/api/my-coach-chats/{self.st.id}/messages/", {"text": "ممنون"}, format="json")
        row = self.c.get(self.B + "chats/").data[0]
        self.assertEqual((row["unread"], row["last_text"]), (1, "ممنون"))
        msgs = self.c.get(self.B + f"chats/{self.st.id}/messages/").data
        self.assertEqual(len(msgs), 2)
        self.assertEqual(self.c.get(self.B + "chats/").data[0]["unread"], 0)
        self.assertEqual(len(self.c.get(self.B + f"chats/{self.st.id}/messages/?after={msgs[0]['id']}").data), 1)
        stranger = APIClient(); stranger.force_authenticate(mkuser("09330000012"))
        self.assertEqual(stranger.get(f"/api/my-coach-chats/{self.st.id}/messages/").status_code, 404)
        self.assertEqual(CoachMessage.objects.count(), 2)

    def test_history_timeline(self):
        self.c.post(self.B + "measurements/", {"student": self.st.id, "measured_at": "2026-10-01", "weight_kg": "80"}, format="json")
        self.c.post(self.B + "finance/fees/", {"student": self.st.id, "title": "شهریه", "amount": 1000}, format="json")
        ev = self.c.get(self.B + f"students/{self.st.id}/history/").data["events"]
        self.assertEqual({e["kind"] for e in ev} >= {"joined", "measurement", "fee"}, True)

    def test_public_directory_and_gym_owner_handle(self):
        owner = mkuser("09330000020", staff=True)
        GymStaffAccess.objects.create(user=owner, gym=self.gym, role="owner", is_active=True)
        o = APIClient(); o.force_authenticate(owner)
        r = o.post(f"/api/gym-panel/gyms/{self.gym.id}/coaches/", {"full_name": "مربی باشگاه", "specialty": "کراسفیت", "username": "gymcoach1",
                                                                  "password": "StrongPass123!", "phone_number": "09330000021", "public_handle": "gym_coach"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["public_handle"], "gym_coach")
        prof = CoachProfile.objects.get(handle="gym_coach")
        prof.is_verified = prof.is_featured = True
        prof.city = "تهران"
        prof.save()
        WorkoutTemplate.objects.create(coach=GymCoach.objects.get(user=prof.user), gym=self.gym, title="برنامهٔ عمومی مبتدی", is_public=True)
        WorkoutTemplate.objects.create(coach=GymCoach.objects.get(user=prof.user), gym=self.gym, title="خصوصی")
        anon = APIClient()
        self.assertEqual([c["handle"] for c in anon.get("/api/coaches/?q=gym_coach").data], ["gym_coach"])
        self.assertEqual(anon.get("/api/coaches/featured/").data[0]["gyms"][0]["name"], "الف")
        d = anon.get("/api/coaches/gym_coach/").data
        self.assertEqual([p["title"] for p in d["public_programs"]], ["برنامهٔ عمومی مبتدی"])
        prof.is_public = False
        prof.save()
        self.assertEqual(anon.get("/api/coaches/gym_coach/").status_code, 404)
        self.assertEqual(o.post(f"/api/gym-panel/gyms/{self.gym.id}/coaches/", {"full_name": "x", "public_handle": "gym_coach"}, format="json").status_code, 400)

    def test_public_profile_edit(self):
        r = self.c.patch("/api/coach-panel/public-profile/", {"handle": "coach_chat", "headline": "مربی بدنسازی", "specialties": ["حجم", "کات"],
                                                              "certifications": [{"title": "مربیگری درجه ۲", "issuer": "فدراسیون", "year": "1398"}], "is_verified": True}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["handle"], r.data["is_verified"]), ("coach_chat", False))
