from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from gym.models import Gym, GymCoach
from gym_panel.coach_models import CoachPost, CoachStudent, TrainingProgram
from users.models import User

from .exercise_library import map_record, persian_name
from .models import BodyMeasurement, Exercise, FeedComment, WorkoutTemplate


class _Base(TestCase):
    def setUp(self):
        self.gym = Gym.objects.create(name="الف", address="a", phone="1", latitude=35.7, longitude=51.4)
        self.gym2 = Gym.objects.create(name="ب", address="a", phone="1", latitude=35.7, longitude=51.4)
        self.u = User.objects.create_user(phone_number="09320000001", password="StrongPass123", gender="male", is_staff_user=True)
        self.coach = GymCoach.objects.create(gym=self.gym, user=self.u, full_name="مربی", specialty="", is_active=True)
        u2 = User.objects.create_user(phone_number="09320000002", password="StrongPass123", gender="male", is_staff_user=True)
        self.other = GymCoach.objects.create(gym=self.gym2, user=u2, full_name="دیگری", specialty="", is_active=True)
        self.st = CoachStudent.objects.create(coach=self.coach, gym=self.gym, full_name="علی")
        self.st2 = CoachStudent.objects.create(coach=self.coach, gym=self.gym, full_name="رضا")
        self.foreign_st = CoachStudent.objects.create(coach=self.other, gym=self.gym2, full_name="غریبه")
        self.c = APIClient(); self.c.force_authenticate(self.u)
        self.o = APIClient(); self.o.force_authenticate(u2)
        self.B = f"/api/coach-panel/gyms/{self.gym.id}/"
        self.lib = Exercise.objects.create(gym=None, name="Barbell Squat", name_fa="اسکات هالتر", primary_muscle="legs",
                                           mechanic="compound", equipment_key="barbell", category="bodybuilding", level="beginner",
                                           training_types=["strength"], images=["https://cdn.example/x.jpg"], source="free-exercise-db")
        self.alt = Exercise.objects.create(gym=None, name="Goblet Squat", name_fa="اسکات گابلت", primary_muscle="legs",
                                           mechanic="compound", equipment_key="kettlebell", category="bodybuilding", level="beginner")
        self.private = Exercise.objects.create(gym=self.gym2, name="Secret move", primary_muscle="legs")

    @staticmethod
    def items(d):
        return d["results"] if isinstance(d, dict) and "results" in d else d


class PhaseOneTests(_Base):
    def test_feed_post_without_image_and_comments_crud(self):
        r = self.c.post(self.B + "feed/", {"caption": "اطلاعیه"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(self.c.post(self.B + "feed/", {"caption": " "}, format="json").status_code, 400)
        post = CoachPost.objects.get(caption="اطلاعیه")
        feed = self.c.get(self.B + "feed/").data
        self.assertIsNone(feed[0]["image"])
        url = self.B + f"feed/{post.id}/comments/"
        cid = self.c.post(url, {"text": "عالی"}, format="json").data["id"]
        self.assertEqual(self.c.patch(f"{url}{cid}/", {"text": "خیلی عالی"}, format="json").data["text"], "خیلی عالی")
        self.assertEqual(self.c.get(self.B + "feed/").data[0]["comments_count"], 1)
        self.assertEqual(self.o.get(f"/api/coach-panel/gyms/{self.gym.id}/feed/{post.id}/comments/").status_code, 403)
        self.assertEqual(self.c.delete(f"{url}{cid}/").status_code, 204)
        self.assertFalse(FeedComment.objects.exists())

    def test_create_responses_include_id(self):
        r = self.c.post(self.B + "training/", {"student": self.st.id, "title": "t", "year": 1405, "month": 8, "exercises": []}, format="json")
        self.assertIn("id", r.data)
        r = self.c.post(self.B + "workouts/", {"student": self.st.id, "title": "w", "performed_at": "2026-11-18T10:00:00Z",
                                               "sets": [{"exercise": self.lib.id, "set_number": 1, "reps": 5, "weight_kg": "100"}]}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertIn("id", r.data)
        r = self.c.post(self.B + "diet/", {"student": self.st.id, "title": "d", "year": 1405, "month": 8, "meals": []}, format="json")
        self.assertIn("id", r.data)


class ProfileAndProgressTests(_Base):
    def test_student_profile_fields(self):
        r = self.c.patch(self.B + f"students/{self.st.id}/", {"height_cm": "180", "goal": "fat_loss", "injuries": "زانو چپ",
                                                              "medical_notes": "آسم", "fitness_level": "beginner"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["goal"], r.data["injuries"]), ("fat_loss", "زانو چپ"))

    def test_measurements_history_validation_and_weight_sync(self):
        url = self.B + "measurements/"
        self.assertEqual(self.c.post(url, {"student": self.st.id, "measured_at": "2026-10-01"}, format="json").status_code, 400)
        self.assertEqual(self.c.post(url, {"student": self.st.id, "measured_at": "2026-10-01", "weight_kg": "900"}, format="json").status_code, 400)
        self.c.post(url, {"student": self.st.id, "measured_at": "2026-10-01", "weight_kg": "90", "body_fat_percent": "25"}, format="json")
        self.c.post(url, {"student": self.st.id, "measured_at": "2026-11-01", "weight_kg": "86.5", "waist_cm": "92"}, format="json")
        self.assertEqual([m["weight_kg"] for m in self.c.get(url + f"?student_id={self.st.id}").data], ["86.5", "90.0"])
        self.st.refresh_from_db()
        self.assertEqual(float(self.st.weight_kg), 86.5)
        self.assertEqual(self.c.post(url, {"student": self.foreign_st.id, "measured_at": "2026-11-01", "weight_kg": "80"}, format="json").status_code, 403)
        self.assertEqual(self.o.get(f"/api/coach-panel/gyms/{self.gym2.id}/measurements/").data, [])

    def test_report(self):
        BodyMeasurement.objects.create(coach=self.coach, student=self.st, gym=self.gym, measured_at="2026-09-01", weight_kg=92)
        BodyMeasurement.objects.create(coach=self.coach, student=self.st, gym=self.gym, measured_at="2026-11-01", weight_kg=88)
        self.c.post(self.B + "workouts/", {"student": self.st.id, "title": "w", "performed_at": "2026-11-18T10:00:00Z",
                                           "sets": [{"exercise": self.lib.id, "set_number": 1, "reps": 5, "weight_kg": "100"}]}, format="json")
        self.c.post(self.B + "prs/", {"student": self.st.id, "exercise": self.lib.id, "value": "120", "unit": "kg", "achieved_at": "2026-11-18"}, format="json")
        r = self.c.get(self.B + f"students/{self.st.id}/report/").data
        self.assertEqual(r["sessions_total"], 1)
        self.assertEqual(r["weight_change"], -4.0)
        self.assertEqual(r["records"][0]["value"], 120.0)
        self.assertEqual(len(r["weekly_sessions"]), 12)
        self.assertEqual(self.c.get(self.B + f"students/{self.foreign_st.id}/report/").status_code, 404)


class LibraryAndPlanTests(_Base):
    def test_library_search_filters_favorites_alternatives_and_isolation(self):
        d = self.c.get(self.B + "exercises/?q=اسکات").data
        names = [e["name"] for e in self.items(d)]
        self.assertIn("Barbell Squat", names)
        self.assertNotIn("Secret move", [e["name"] for e in self.items(self.c.get(self.B + "exercises/?page_size=100").data)])
        self.assertEqual([e["name"] for e in self.items(self.c.get(self.B + "exercises/?equipment=kettlebell").data)], ["Goblet Squat"])
        self.assertEqual(self.c.post(self.B + f"exercises/{self.lib.id}/favorite/").data["is_favorite"], True)
        self.assertEqual([e["id"] for e in self.items(self.c.get(self.B + "exercises/?favorites=1").data)], [self.lib.id])
        det = self.c.get(self.B + f"exercises/{self.lib.id}/").data
        self.assertEqual([a["name"] for a in det["alternatives"]], ["Goblet Squat"])
        self.assertTrue(det["is_favorite"])
        self.assertEqual(self.c.get(self.B + f"exercises/{self.private.id}/").status_code, 404)
        self.assertEqual(self.c.patch(self.B + f"exercises/{self.lib.id}/", {"name": "x"}, format="json").status_code, 404)
        self.assertGreaterEqual(self.c.get(self.B + "exercises/meta/").data["total"], 2)

    def test_plan_with_library_exercise_details_and_student_app(self):
        r = self.c.post(self.B + "training/", {"student": self.st.id, "title": "قدرت", "year": 1405, "month": 8, "exercises": [
            {"day_of_week": 0, "exercise": self.lib.id, "exercise_name": "", "sets": 5, "reps": "5", "weight_kg": "80",
             "rest_seconds": 180, "tempo": "3-1-1-0", "notes": "کمر صاف"}]}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        bad = self.c.post(self.B + "training/", {"student": self.st.id, "title": "x", "year": 1405, "month": 8,
                                                 "exercises": [{"exercise": self.private.id, "exercise_name": "x"}]}, format="json")
        self.assertEqual(bad.status_code, 400)
        prog = self.c.get(self.B + "training/").data
        ex = self.items(prog)[0]["exercises"][0]
        self.assertEqual((ex["exercise_name"], ex["tempo"], ex["weight_kg"], ex["exercise_image"]), ("اسکات هالتر", "3-1-1-0", "80.0", "https://cdn.example/x.jpg"))
        # student app keeps working and sees the new fields
        user = User.objects.create_user(phone_number="09320000009", password="StrongPass123", gender="male")
        CoachStudent.objects.filter(pk=self.st.pk).update(fitopia_user=user)
        s = APIClient(); s.force_authenticate(user)
        mine = s.get("/api/my-programs/").data
        self.assertEqual(mine["training"][0]["exercises"][0]["tempo"], "3-1-1-0")

    def test_templates_save_apply_and_duplicate(self):
        pid = self.c.post(self.B + "training/", {"student": self.st.id, "title": "PPL", "year": 1405, "month": 8, "exercises": [
            {"day_of_week": 0, "exercise": self.lib.id, "exercise_name": "اسکات", "sets": 4, "reps": "8"}]}, format="json").data["id"]
        tpl = self.c.post(self.B + f"training/{pid}/duplicate/", {"as_template": True, "title": "قالب PPL"}, format="json")
        self.assertEqual(tpl.status_code, 201)
        self.assertEqual(len(tpl.data["exercises"]), 1)
        r = self.c.post(self.B + f"templates/{tpl.data['id']}/apply/", {"student": self.st2.id, "year": 1405, "month": 9}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["exercises"][0]["exercise"], self.lib.id)
        dup = self.c.post(self.B + f"training/{pid}/duplicate/", {"student": self.st2.id, "year": 1405, "month": 10}, format="json")
        self.assertEqual(dup.status_code, 201)
        self.assertEqual(TrainingProgram.objects.filter(student=self.st2).count(), 2)
        self.assertEqual(self.c.post(self.B + f"templates/{tpl.data['id']}/apply/", {"student": self.foreign_st.id, "year": 1405, "month": 9}, format="json").status_code, 400)
        self.assertEqual(self.o.get(f"/api/coach-panel/gyms/{self.gym2.id}/templates/").data, [])
        self.assertEqual(WorkoutTemplate.objects.count(), 1)


class ImportTests(TestCase):
    def test_persian_names_and_mapping(self):
        self.assertEqual(persian_name("Dumbbell Shoulder Press"), "پرس سرشانه دمبل")
        self.assertEqual(persian_name("Romanian Deadlift"), "ددلیفت رومانیایی")
        m = map_record({"id": "X", "name": "Cat Stretch", "level": "beginner", "equipment": None, "category": "stretching",
                        "primaryMuscles": ["lower back"], "secondaryMuscles": [], "instructions": ["a"], "images": ["X/0.jpg"]})
        self.assertEqual((m["primary_muscle"], m["category"], m["equipment_key"]), ("back", "mobility", "bodyweight"))
        self.assertIn("rehab", m["training_types"])
        self.assertTrue(m["images"][0].startswith("https://cdn.jsdelivr.net/gh/yuhonas/free-exercise-db@"))

    def test_import_is_idempotent(self):
        call_command("import_exercise_library", verbosity=0)
        n = Exercise.objects.filter(gym__isnull=True).count()
        self.assertGreater(n, 800)
        call_command("import_exercise_library", verbosity=0)
        self.assertEqual(Exercise.objects.filter(gym__isnull=True).count(), n)
