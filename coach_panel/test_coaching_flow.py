from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from gym.models import Gym, GymCoach
from gym_panel.coach_models import CoachStudent, TrainingExercise, TrainingProgram
from users.models import User

from .banks import detect_bank, luhn_ok
from .models import CoachPayment, CoachProfile, Exercise, PaymentReceipt

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx"
       b"\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\xa0\xa1\x00\x00\x00\x00IEND\xaeB`\x82")


def card(prefix):
    """Valid (Luhn) 16-digit card with the given 6-digit BIN."""
    base = prefix + "000000000"
    for d in range(10):
        if luhn_ok(base + str(d)):
            return base + str(d)


class CoachingFlowTests(TestCase):
    def setUp(self):
        self.gym = Gym.objects.create(name="الف", address="a", phone="1", latitude=35.7, longitude=51.4)
        self.cu = User.objects.create_user(phone_number="09340000001", password="StrongPass123", gender="male", is_staff_user=True, full_name="مربی")
        self.coach = GymCoach.objects.create(gym=self.gym, user=self.cu, full_name="مربی", specialty="", is_active=True)
        CoachProfile.objects.create(user=self.cu, handle="coach_a", display_name="مربی الف")
        self.mu = User.objects.create_user(phone_number="09340000002", password="StrongPass123", gender="female", full_name="مریم")
        self.c = APIClient(); self.c.force_authenticate(self.cu)
        self.m = APIClient(); self.m.force_authenticate(self.mu)
        self.B = f"/api/coach-panel/gyms/{self.gym.id}/"

    def test_bank_detection_and_card_validation(self):
        self.assertEqual(detect_bank(card("610433"))["code"], "mellat")
        self.assertEqual(detect_bank(card("603799"))["name"], "بانک ملی")
        self.assertEqual(self.c.post("/api/coach-panel/bank-cards/", {"card_number": card("610433")[:15] + str((int(card("610433")[15]) + 1) % 10), "holder_name": "مربی الف"}, format="json").status_code, 400)
        r = self.c.post("/api/coach-panel/bank-cards/", {"card_number": "۶۱۰۴" + card("610433")[4:], "holder_name": "مربی الف"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["bank_code"], r.data["is_default"]), ("mellat", True))
        r2 = self.c.post("/api/coach-panel/bank-cards/", {"card_number": card("621986"), "holder_name": "مربی الف", "is_default": True}, format="json").data
        cards = self.c.get("/api/coach-panel/bank-cards/").data
        self.assertEqual([x["is_default"] for x in cards if x["id"] == r.data["id"]], [False])
        self.assertEqual(self.c.delete(f"/api/coach-panel/bank-cards/{r2['id']}/").status_code, 204)
        self.assertTrue(self.c.get("/api/coach-panel/bank-cards/").data[0]["is_default"])

    def test_request_accept_receipt_approve_and_member_views(self):
        cid = self.c.post("/api/coach-panel/bank-cards/", {"card_number": card("610433"), "holder_name": "مربی الف"}, format="json").data["id"]
        r = self.m.post("/api/my-coaching/requests/", {"coach_handle": "coach_a", "kind": "both", "goal": "fat_loss", "message": "۲ ماه وقت دارم"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(self.m.post("/api/my-coaching/requests/", {"coach_handle": "coach_a"}, format="json").status_code, 400)
        req = self.c.get(self.B + "requests/?status=pending").data[0]
        self.assertEqual((req["user_name"], req["user_phone"]), ("مریم", ""))
        acc = self.c.post(self.B + f"requests/{req['id']}/accept/", {"price": "1500000", "note": "از شنبه شروع می‌کنیم"}, format="json")
        self.assertEqual(acc.status_code, 200, acc.data)
        st = CoachStudent.objects.get(fitopia_user=self.mu)
        self.assertEqual((st.coach_id, st.goal), (self.coach.id, "fat_loss"))
        mine = self.m.get("/api/my-coaching/coaches/").data[0]
        self.assertEqual((mine["balance"], mine["cards"][0]["bank_code"], mine["unread"]), (1500000, "mellat", 1))
        fee_id = mine["fees"][0]["id"]
        up = self.m.post("/api/my-coaching/receipts/", {"link_id": st.id, "fee": fee_id, "card": cid, "amount": "1500000", "paid_at": "2026-11-20",
                                                        "ref_number": "123456", "image": SimpleUploadedFile("r.png", PNG, content_type="image/png")}, format="multipart")
        self.assertEqual(up.status_code, 201, up.data)
        rec = self.c.get(self.B + "receipts/?status=pending").data
        self.assertEqual(len(rec), 1)
        self.assertEqual(self.c.post(self.B + f"receipts/{rec[0]['id']}/reject/", {}, format="json").status_code, 400)
        ok = self.c.post(self.B + f"receipts/{rec[0]['id']}/approve/", {}, format="json")
        self.assertEqual(ok.data["status"], "approved")
        self.assertEqual(CoachPayment.objects.get().method, "card")
        self.assertEqual(self.m.get("/api/my-coaching/coaches/").data[0]["balance"], 0)
        self.assertEqual(self.c.post(self.B + f"receipts/{rec[0]['id']}/approve/", {}, format="json").status_code, 400)

    def test_reject_cancel_and_isolation(self):
        rid = self.m.post("/api/my-coaching/requests/", {"coach_handle": "coach_a"}, format="json").data["id"]
        self.assertEqual(self.m.post(f"/api/my-coaching/requests/{rid}/cancel/").data["status"], "cancelled")
        rid = self.m.post("/api/my-coaching/requests/", {"coach_handle": "coach_a"}, format="json").data["id"]
        self.assertEqual(self.c.post(self.B + f"requests/{rid}/reject/", {"note": "ظرفیت تکمیل است"}, format="json").data["status"], "rejected")
        self.assertEqual(self.m.get("/api/my-coaching/requests/").data[0]["coach_note"], "ظرفیت تکمیل است")
        other = User.objects.create_user(phone_number="09340000003", password="StrongPass123", gender="male")
        o = APIClient(); o.force_authenticate(other)
        st = CoachStudent.objects.create(coach=self.coach, gym=self.gym, full_name="x", fitopia_user=self.mu)
        bad = o.post("/api/my-coaching/receipts/", {"link_id": st.id, "amount": "10", "image": SimpleUploadedFile("r.png", PNG, content_type="image/png")}, format="multipart")
        self.assertEqual(bad.status_code, 404)
        self.assertEqual(PaymentReceipt.objects.count(), 0)

    def test_member_exercise_access_only_for_own_programmes(self):
        ex = Exercise.objects.create(gym=None, name="Squat", name_fa="اسکات", steps=["a"], images=["https://x/0.jpg"])
        other = Exercise.objects.create(gym=None, name="Bench")
        st = CoachStudent.objects.create(coach=self.coach, gym=self.gym, full_name="مریم", fitopia_user=self.mu)
        prog = TrainingProgram.objects.create(coach=self.coach, student=st, title="t", year=2026, month=11, status="active")
        TrainingExercise.objects.create(program=prog, exercise=ex, exercise_name="اسکات")
        self.assertEqual(self.m.get(f"/api/my-coaching/exercises/{ex.id}/").data["name_fa"], "اسکات")
        self.assertEqual(self.m.get(f"/api/my-coaching/exercises/{other.id}/").status_code, 403)
