from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from gym.models import Gym
from gym_panel.models import GymStaffAccess, StaffPermission
from users.models import User

PWD = "Str0ng!Pass99"


def mk(phone, **kw):
    return User.objects.create_user(phone_number=phone, password="StrongPass123", gender="male", **kw)


class EmployeeInlineAccountTests(TestCase):
    def setUp(self):
        cache.clear()
        self.gym = Gym.objects.create(name="G", address="a", phone="1", latitude=1, longitude=1)
        self.owner = mk("09201000001", is_staff_user=True)
        GymStaffAccess.objects.create(user=self.owner, gym=self.gym, role="owner")
        self.c = APIClient(); self.c.force_authenticate(self.owner)
        self.url = f"/api/gym-panel/gyms/{self.gym.id}/employees/"

    def test_create_employee_with_new_account_without_otp(self):
        r = self.c.post(self.url, {"full_name": "پذیرش", "phone_number": "09201000002", "username": "recep1",
                                   "password": PWD, "role": "receptionist"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        u = User.objects.get(phone_number="09201000002")
        self.assertTrue(u.is_staff_user)
        self.assertTrue(u.check_password(PWD))
        self.assertEqual(r.data["user"], u.pk)
        self.assertEqual(r.data["username"], "recep1")
        self.assertNotIn("password", r.data)
        self.assertTrue(GymStaffAccess.objects.filter(gym=self.gym, user=u, role="receptionist").exists())
        # کارمند جدید می‌تواند وارد پنل شود
        login = APIClient().post("/api/gym-panel/auth/login/", {"username": "recep1", "password": PWD}, format="json")
        self.assertEqual(login.status_code, 200)

    def test_validation_and_no_hijack(self):
        base = {"role": "staff"}
        bad = [
            {**base},  # نه user نه حساب
            {**base, "phone_number": "09201000003"},  # بدون رمز
            {**base, "password": PWD},  # بدون موبایل/نام کاربری
            {**base, "phone_number": "09201000003", "password": "12345678"},  # رمز ضعیف
            {**base, "phone_number": "123", "password": PWD},  # موبایل نامعتبر
            {**base, "phone_number": "09201000001", "password": PWD},  # موبایل متعلق به مالک
            {**base, "user": self.owner.pk, "phone_number": "09201000009", "password": PWD},  # هر دو
        ]
        for body in bad:
            self.assertEqual(self.c.post(self.url, body, format="json").status_code, 400, body)
        self.assertEqual(User.objects.count(), 1)

    def test_existing_user_flow_still_works_and_duplicates_rejected(self):
        other = mk("09201000004")
        self.assertEqual(self.c.post(self.url, {"user": other.pk, "role": "staff"}, format="json").status_code, 201)
        self.assertEqual(self.c.post(self.url, {"user": other.pk, "role": "staff"}, format="json").status_code, 400)

    def test_permission_and_role_guards_still_apply(self):
        recep = mk("09201000005", is_staff_user=True)
        GymStaffAccess.objects.create(user=recep, gym=self.gym, role="receptionist")
        c2 = APIClient(); c2.force_authenticate(recep)
        r = c2.post(self.url, {"phone_number": "09201000006", "password": PWD, "role": "staff"}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertFalse(User.objects.filter(phone_number="09201000006").exists())
        mgr = mk("09201000007", is_staff_user=True)
        acc = GymStaffAccess.objects.create(user=mgr, gym=self.gym, role="manager")
        StaffPermission.objects.create(staff_access=acc, code="employee.manage")
        c3 = APIClient(); c3.force_authenticate(mgr)
        r = c3.post(self.url, {"phone_number": "09201000008", "password": PWD, "role": "owner"}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_account_fields_not_accepted_on_update(self):
        r = self.c.post(self.url, {"phone_number": "09201000010", "password": PWD, "role": "staff"}, format="json")
        r2 = self.c.patch(f"{self.url}{r.data['id']}/", {"password": "Another!Pass88"}, format="json")
        self.assertEqual(r2.status_code, 400)
        self.assertTrue(User.objects.get(phone_number="09201000010").check_password(PWD))


class MyGymsPermissionsTests(TestCase):
    def test_login_and_gyms_expose_explicit_permissions(self):
        gym = Gym.objects.create(name="G", address="a", phone="1", latitude=1, longitude=1)
        u = mk("09202000001", username="coach_x", is_staff_user=True)
        acc = GymStaffAccess.objects.create(user=u, gym=gym, role="staff")
        StaffPermission.objects.create(staff_access=acc, code="finance.view")
        StaffPermission.objects.create(staff_access=acc, code="attendance.view")
        c = APIClient()
        r = c.post("/api/gym-panel/auth/login/", {"username": "coach_x", "password": "StrongPass123"}, format="json")
        self.assertEqual(r.data["gyms"][0]["permissions"], ["attendance.view", "finance.view"])
        c.force_authenticate(u)
        self.assertEqual(c.get("/api/gym-panel/gyms/").json()[0]["permissions"], ["attendance.view", "finance.view"])
