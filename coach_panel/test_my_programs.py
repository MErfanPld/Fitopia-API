from django.test import TestCase
from rest_framework.test import APIClient

from gym.models import Gym, GymCoach
from gym_panel.coach_models import CoachStudent, DietMeal, DietProgram, SupplementItem, SupplementProgram, TrainingExercise, TrainingProgram
from users.models import User


class MyProgramsTests(TestCase):
    def setUp(self):
        self.gym = Gym.objects.create(name="باشگاه الف", address="a", phone="1", latitude=35.7, longitude=51.4)
        self.coach = GymCoach.objects.create(gym=self.gym, full_name="مربی رضا", specialty="", is_active=True)
        self.u = User.objects.create_user(phone_number="09310000001", password="StrongPass123", gender="male")
        self.other = User.objects.create_user(phone_number="09310000002", password="StrongPass123", gender="male")
        self.st = CoachStudent.objects.create(coach=self.coach, gym=self.gym, fitopia_user=self.u, full_name="علی")
        self.unlinked = CoachStudent.objects.create(coach=self.coach, gym=self.gym, full_name="بی‌حساب", phone="09310000001")
        t = TrainingProgram.objects.create(coach=self.coach, student=self.st, title="حجم", year=1405, month=8, status="active")
        TrainingExercise.objects.create(program=t, day_of_week=0, exercise_name="پرس سینه", sets=4, reps="8-10")
        TrainingProgram.objects.create(coach=self.coach, student=self.st, title="پیش‌نویس", year=1405, month=9, status="draft")
        TrainingProgram.objects.create(coach=self.coach, student=self.unlinked, title="مال دیگری", year=1405, month=8)
        d = DietProgram.objects.create(coach=self.coach, student=self.st, title="کات", year=1405, month=8, daily_calories=2200)
        DietMeal.objects.create(program=d, meal_type="breakfast", items="جو دوسر")
        s = SupplementProgram.objects.create(coach=self.coach, student=self.st, title="مکمل", year=1405, month=8)
        SupplementItem.objects.create(program=s, name="کراتین", dosage="5g")
        self.c = APIClient()

    def test_linked_user_sees_published_programs_with_details(self):
        self.c.force_authenticate(self.u)
        d = self.c.get("/api/my-programs/").data
        self.assertEqual([p["title"] for p in d["training"]], ["حجم"])
        self.assertEqual(d["training"][0]["exercises"][0]["exercise_name"], "پرس سینه")
        self.assertEqual((d["training"][0]["coach_name"], d["training"][0]["gym_name"]), ("مربی رضا", "باشگاه الف"))
        self.assertNotIn("student", d["training"][0])
        self.assertEqual(d["diet"][0]["meals"][0]["items"], "جو دوسر")
        self.assertEqual(d["supplements"][0]["items"][0]["name"], "کراتین")

    def test_other_user_and_phone_only_match_see_nothing(self):
        self.c.force_authenticate(self.other)
        self.assertEqual(self.c.get("/api/my-programs/").data, {"training": [], "diet": [], "supplements": []})

    def test_inactive_student_hidden_and_anonymous_rejected(self):
        CoachStudent.objects.filter(pk=self.st.pk).update(is_active=False)
        self.c.force_authenticate(self.u)
        self.assertEqual(self.c.get("/api/my-programs/").data["training"], [])
        self.assertEqual(APIClient().get("/api/my-programs/").status_code, 401)


class CoachMyGymsTests(TestCase):
    def test_lists_only_gyms_where_user_coaches(self):
        from gym_panel.models import GymStaffAccess
        u = User.objects.create_user(phone_number="09310000009", password="StrongPass123", gender="male")
        g1 = Gym.objects.create(name="ب", address="a", phone="1", latitude=35.7, longitude=51.4)
        g2 = Gym.objects.create(name="الف", address="a", phone="1", latitude=35.7, longitude=51.4)
        g3 = Gym.objects.create(name="ج", address="a", phone="1", latitude=35.7, longitude=51.4)
        GymCoach.objects.create(gym=g1, user=u, full_name="x", specialty="", is_active=True)
        GymStaffAccess.objects.create(user=u, gym=g2, role="coach")
        GymStaffAccess.objects.create(user=u, gym=g3, role="receptionist")
        c = APIClient(); c.force_authenticate(u)
        self.assertEqual([x["name"] for x in c.get("/api/coach-panel/my-gyms/").data], ["الف", "ب"])


class AutoLinkByPhoneTests(TestCase):
    def test_student_with_customer_phone_is_linked_and_sees_programs(self):
        from gym_panel.models import GymCustomer, GymStaffAccess
        gym = Gym.objects.create(name="ج", address="a", phone="1", latitude=35.7, longitude=51.4)
        coach_user = User.objects.create_user(phone_number="09310000050", password="StrongPass123", gender="male", is_staff_user=True)
        GymStaffAccess.objects.create(user=coach_user, gym=gym, role="coach")
        member = User.objects.create_user(phone_number="09310000051", password="StrongPass123", gender="male")
        stranger = User.objects.create_user(phone_number="09310000052", password="StrongPass123", gender="male")
        GymCustomer.objects.create(gym=gym, fitopia_user=member, full_name="عضو", phone="09310000051", join_date="2026-01-01")
        c = APIClient(); c.force_authenticate(coach_user)
        r = c.post(f"/api/coach-panel/gyms/{gym.id}/students/", {"full_name": "عضو", "phone": "۰۹۳۱۰۰۰۰۰۵۱"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        st = CoachStudent.objects.get(pk=r.data["id"])
        self.assertEqual(st.fitopia_user_id, member.id)
        # a phone of a Fitopia user who is NOT a customer of this gym is not linked
        r2 = c.post(f"/api/coach-panel/gyms/{gym.id}/students/", {"full_name": "غریبه", "phone": "09310000052"}, format="json")
        self.assertIsNone(CoachStudent.objects.get(pk=r2.data["id"]).fitopia_user_id)
        _ = stranger
