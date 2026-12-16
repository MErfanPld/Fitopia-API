"""
تست‌های رگرسیون ممیزی امنیتی (Security audit regression tests).

هر تست یک آسیب‌پذیری/باگ تأییدشده را پوشش می‌دهد.
"""
from datetime import date, timedelta

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from gym.models import Gym, GymCoach, Sport, SportCategory
from gym_panel.coach_models import CoachStudent, TrainingProgram
from gym_panel.models import (
    FinanceTransaction, GymCustomer, GymStaffAccess, StaffPermission,
)
from subscriptions.models import Plan, UserSubscription
from tokens.models import GymToken
from users.models import User
from users.utils import upload_user_avatar

PWD = "StrongPass123"


def mk_user(phone, username=None, staff=False, **kw):
    return User.objects.create_user(
        phone_number=phone, username=username, password=PWD,
        gender="male", is_staff_user=staff, **kw,
    )


def mk_gym(name, phone="0211"):
    return Gym.objects.create(
        name=name, address="A", phone=phone, latitude=35.7, longitude=51.4,
    )


class AuthThrottleAndUploadTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()

    def test_login_is_rate_limited(self):
        for _ in range(10):
            r = self.client.post(
                "/api/accounts/login/",
                {"username": "nobody", "password": "x"}, format="json",
            )
            self.assertEqual(r.status_code, status.HTTP_401_UNAUTHORIZED)
        r = self.client.post(
            "/api/accounts/login/",
            {"username": "nobody", "password": "x"}, format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_gym_panel_login_is_rate_limited(self):
        for _ in range(10):
            self.client.post(
                "/api/gym-panel/auth/login/",
                {"username": "nobody", "password": "x"}, format="json",
            )
        r = self.client.post(
            "/api/gym-panel/auth/login/",
            {"username": "nobody", "password": "x"}, format="json",
        )
        self.assertEqual(r.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_avatar_extension_is_sanitised(self):
        u = mk_user("09120000001")
        path = upload_user_avatar(u, "evil.html")
        self.assertTrue(path.endswith(".jpg"))
        self.assertNotIn("html", path)
        self.assertTrue(upload_user_avatar(u, "ok.PNG").endswith(".png"))

    def tearDown(self):
        cache.clear()


class PlatformAdminLoginTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user(
            phone_number="09120000009", username="adm", password=PWD,
            gender="male", is_staff=True,
        )

    def test_open_redirect_blocked(self):
        r = self.client.post(
            "/panel/login/?next=https://evil.example/phish",
            {"username": "adm", "password": PWD},
        )
        self.assertEqual(r.status_code, 302)
        self.assertNotIn("evil.example", r["Location"])

    def test_safe_next_allowed(self):
        r = self.client.post(
            "/panel/login/?next=/panel/gyms/",
            {"username": "adm", "password": PWD},
        )
        self.assertEqual(r["Location"], "/panel/gyms/")

    def test_non_superuser_cannot_edit_superuser(self):
        su = User.objects.create_user(
            phone_number="09120000010", username="root", password=PWD,
            gender="male", is_staff=True, is_superuser=True,
        )
        self.client.login(username="adm", password=PWD)
        self.client.force_login(self.admin)
        r = self.client.post(
            f"/panel/users/{su.pk}/",
            {"full_name": "x", "phone_number": "09120000010",
             "username": "root", "gender": "male", "is_staff": "on"},
        )
        su.refresh_from_db()
        self.assertTrue(su.is_active)  # is_active not posted → would be False if saved
        self.assertEqual(su.full_name, "")


class TokenSecurityTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.gym_a = mk_gym("A")
        self.gym_b = mk_gym("B", "0212")
        self.owner_a = mk_user("09121000001", "ownera", staff=True)
        self.owner_b = mk_user("09121000002", "ownerb", staff=True)
        GymStaffAccess.objects.create(user=self.owner_a, gym=self.gym_a, role="owner")
        GymStaffAccess.objects.create(user=self.owner_b, gym=self.gym_b, role="owner")
        self.member = mk_user("09121000003", "member", full_name="Secret Name")
        self.plan = Plan.objects.create(
            name="P", price=1, duration_days=30, token_count=1,
        )
        self.plan.gyms.add(self.gym_a, self.gym_b)
        self.sport = Sport.objects.create(
            name="بدنسازی", category=SportCategory.objects.create(title="ورزش", slug="sport"),
        )
        for gym in self.plan.gyms.all():
            gym.sports.add(self.sport)
            self.plan.sport_access.create(gym=gym, sport=self.sport)
        self.sub = UserSubscription.objects.create(
            user=self.member, plan=self.plan, paid_amount=1,
        )

    def test_quota_cannot_be_exceeded_by_parallel_tokens(self):
        t_a = GymToken.objects.create(subscription=self.sub, gym=self.gym_a)
        t_b = GymToken.objects.create(subscription=self.sub, gym=self.gym_b)
        self.assertTrue(t_a.use(sport_id=self.sport.pk))
        self.assertFalse(t_b.use(sport_id=self.sport.pk))
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.tokens_used, 1)
        t_b.refresh_from_db()
        self.assertEqual(t_b.status, "active")

    def test_expired_subscription_cannot_be_consumed(self):
        UserSubscription.objects.filter(pk=self.sub.pk).update(
            end_date=timezone.now() - timedelta(minutes=1)
        )
        t = GymToken.objects.create(subscription=self.sub, gym=self.gym_a)
        self.assertFalse(t.use(sport_id=self.sport.pk))

    def test_lookup_hides_pii_of_other_gyms_used_token(self):
        t = GymToken.objects.create(subscription=self.sub, gym=self.gym_a)
        self.assertTrue(t.use(sport_id=self.sport.pk))
        # مالک باشگاه B هیچ ارتباطی با توکن باشگاه A ندارد
        self.plan.gyms.remove(self.gym_b)
        self.client.force_authenticate(self.owner_b)
        r = self.client.post(
            f"/api/gym-panel/gyms/{self.gym_b.id}/tokens/lookup/",
            {"sport_id": self.sport.pk, "token_code": t.token_code}, format="json",
        )
        self.assertEqual(r.status_code, 400)
        self.assertIsNone(r.data["user"])
        # مالک باشگاه A اطلاعات را می‌بیند
        self.client.force_authenticate(self.owner_a)
        r = self.client.post(
            f"/api/gym-panel/gyms/{self.gym_a.id}/tokens/lookup/",
            {"sport_id": self.sport.pk, "token_code": t.token_code}, format="json",
        )
        self.assertEqual(r.data["user"]["full_name"], "Secret Name")

    def test_accountant_cannot_admit_tokens(self):
        acc = mk_user("09121000004", "acc", staff=True)
        GymStaffAccess.objects.create(user=acc, gym=self.gym_a, role="accountant")
        t = GymToken.objects.create(subscription=self.sub, gym=self.gym_a)
        self.client.force_authenticate(acc)
        r = self.client.post(
            f"/api/gym-panel/gyms/{self.gym_a.id}/tokens/admit/",
            {"sport_id": self.sport.pk, "token_code": t.token_code}, format="json",
        )
        self.assertEqual(r.status_code, 403)
        t.refresh_from_db()
        self.assertEqual(t.status, "active")

    def test_validate_requires_gym_staff(self):
        t = GymToken.objects.create(subscription=self.sub, gym=self.gym_a)
        stranger = mk_user("09121000005", "stranger")
        self.client.force_authenticate(stranger)
        r = self.client.post(
            "/api/tokens/validate/", {"sport_id": self.sport.pk, "token_code": t.token_code}, format="json",
        )
        self.assertEqual(r.status_code, 403)

    def test_failed_consume_does_not_bind_universal_token(self):
        t = GymToken.objects.create(subscription=self.sub, gym=None)
        UserSubscription.objects.filter(pk=self.sub.pk).update(tokens_used=1)
        self.client.force_authenticate(self.owner_a)
        r = self.client.post(
            f"/api/gym-panel/gyms/{self.gym_a.id}/tokens/admit/",
            {"sport_id": self.sport.pk, "token_code": t.token_code}, format="json",
        )
        self.assertEqual(r.status_code, 400)
        t.refresh_from_db()
        self.assertIsNone(t.gym_id)


class GymPanelRoleTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.gym = mk_gym("G")
        self.other_gym = mk_gym("O", "0212")
        self.owner = mk_user("09122000001", "owner", staff=True)
        self.recep = mk_user("09122000002", "recep", staff=True)
        self.manager = mk_user("09122000003", "mgr", staff=True)
        self.acc = mk_user("09122000004", "acc", staff=True)
        GymStaffAccess.objects.create(user=self.owner, gym=self.gym, role="owner")
        self.recep_access = GymStaffAccess.objects.create(
            user=self.recep, gym=self.gym, role="receptionist")
        self.mgr_access = GymStaffAccess.objects.create(
            user=self.manager, gym=self.gym, role="manager")
        GymStaffAccess.objects.create(user=self.acc, gym=self.gym, role="accountant")
        self.owner_access = GymStaffAccess.objects.get(user=self.owner)
        self.other_owner = mk_user("09122000005", "owner2", staff=True)
        GymStaffAccess.objects.create(
            user=self.other_owner, gym=self.other_gym, role="owner")
        self.customer = GymCustomer.objects.create(
            gym=self.gym, full_name="Ali", phone="0913", join_date=date.today(),
            source="manual", added_by=self.owner,
        )
        cat = SportCategory.objects.create(title="C", slug="c-audit")
        self.sport = Sport.objects.create(category=cat, name="Yoga")
        global PRICE
        PRICE = {"sport": self.sport.id, "session_price": 1, "monthly_price": 1,
                 "quarterly_price": 1, "yearly_price": 1}

    # --- legacy customer / price endpoints respect role permissions ---
    def test_receptionist_cannot_delete_customer(self):
        self.client.force_authenticate(self.recep)
        r = self.client.delete(
            f"/api/gym-panel/gyms/{self.gym.id}/customers/{self.customer.id}/")
        self.assertEqual(r.status_code, 403)
        self.assertTrue(GymCustomer.objects.filter(pk=self.customer.pk).exists())

    def test_accountant_cannot_create_customer_legacy(self):
        self.client.force_authenticate(self.acc)
        r = self.client.post(
            f"/api/gym-panel/gyms/{self.gym.id}/customers/",
            {"full_name": "X", "phone": "1", "join_date": "2025-01-01"},
            format="json",
        )
        self.assertEqual(r.status_code, 403)

    def test_receptionist_cannot_change_prices_or_gym_info(self):
        self.client.force_authenticate(self.recep)
        r = self.client.post(
            f"/api/gym-panel/gyms/{self.gym.id}/prices/",
            PRICE, format="json")
        self.assertEqual(r.status_code, 403)
        r = self.client.patch(
            f"/api/gym-panel/gyms/{self.gym.id}/update/",
            {"description": "hacked"}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_owner_can_still_manage_prices(self):
        self.client.force_authenticate(self.owner)
        r = self.client.post(
            f"/api/gym-panel/gyms/{self.gym.id}/prices/",
            PRICE, format="json")
        self.assertEqual(r.status_code, 201, r.data)

    # --- employees: privilege escalation ---
    def _give_manage(self):
        StaffPermission.objects.create(
            staff_access=self.mgr_access, code="employee.manage")
        StaffPermission.objects.create(
            staff_access=self.mgr_access, code="employee.view")

    def test_manager_cannot_grant_owner_role(self):
        self._give_manage()
        new_user = mk_user("09122000010", "new")
        self.client.force_authenticate(self.manager)
        r = self.client.post(
            f"/api/gym-panel/gyms/{self.gym.id}/employees/",
            {"user": new_user.id, "role": "owner"}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_manager_cannot_edit_or_delete_owner(self):
        self._give_manage()
        self.client.force_authenticate(self.manager)
        url = f"/api/gym-panel/gyms/{self.gym.id}/employees/{self.owner_access.id}/"
        self.assertEqual(
            self.client.patch(url, {"is_active": False}, format="json").status_code, 403)
        self.assertEqual(self.client.delete(url).status_code, 403)
        r = self.client.put(
            f"/api/gym-panel/gyms/{self.gym.id}/employees/"
            f"{self.owner_access.id}/permissions/",
            {"codes": []}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_manager_cannot_self_promote(self):
        self._give_manage()
        self.client.force_authenticate(self.manager)
        url = f"/api/gym-panel/gyms/{self.gym.id}/employees/{self.mgr_access.id}/"
        self.assertEqual(
            self.client.patch(url, {"role": "owner"}, format="json").status_code, 403)
        r = self.client.put(
            f"{url}permissions/", {"codes": ["finance.refund"]}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_employee_user_cannot_be_swapped_and_duplicates_rejected(self):
        self.client.force_authenticate(self.owner)
        r = self.client.post(
            f"/api/gym-panel/gyms/{self.gym.id}/employees/",
            {"user": self.recep.id, "role": "staff"}, format="json")
        self.assertEqual(r.status_code, 400)
        url = f"/api/gym-panel/gyms/{self.gym.id}/employees/{self.recep_access.id}/"
        r = self.client.patch(url, {"user": self.acc.id}, format="json")
        self.assertEqual(r.status_code, 400)

    # --- cross-tenant references ---
    def test_course_cannot_reference_other_gym_coach(self):
        foreign = GymCoach.objects.create(
            gym=self.other_gym, full_name="F", specialty="x")
        self.client.force_authenticate(self.owner)
        r = self.client.post(
            f"/api/gym-panel/gyms/{self.gym.id}/courses/",
            {"sport": self.sport.id, "coach": foreign.id, "title": "T",
             "start_date": "2025-01-01", "end_date": "2025-02-01", "price": 1},
            format="json")
        self.assertEqual(r.status_code, 400)

    def test_payment_cannot_reference_other_gym_transaction(self):
        tx = FinanceTransaction.objects.create(
            gym=self.other_gym, type="income", category="other_income",
            amount=10, date=date.today())
        self.client.force_authenticate(self.owner)
        r = self.client.post(
            f"/api/gym-panel/gyms/{self.gym.id}/finance/payments/",
            {"customer": self.customer.id, "total_price": 10, "amount_paid": 5,
             "related_transaction": tx.id}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_customer_cannot_reference_other_gym_coach(self):
        foreign = GymCoach.objects.create(
            gym=self.other_gym, full_name="F", specialty="x")
        self.client.force_authenticate(self.owner)
        r = self.client.patch(
            f"/api/gym-panel/gyms/{self.gym.id}/members/{self.customer.id}/",
            {"coach": foreign.id}, format="json")
        self.assertEqual(r.status_code, 400)

    # --- refunds ---
    def test_cumulative_refunds_cannot_exceed_transaction(self):
        tx = FinanceTransaction.objects.create(
            gym=self.gym, type="income", category="other_income",
            amount=100, date=date.today())
        self.client.force_authenticate(self.owner)
        url = f"/api/gym-panel/gyms/{self.gym.id}/finance/refunds/"
        r = self.client.post(
            url, {"original_transaction": tx.id, "amount": 60, "reason": "a"},
            format="json")
        self.assertEqual(r.status_code, 201, r.data)
        r = self.client.post(
            url, {"original_transaction": tx.id, "amount": 60, "reason": "b"},
            format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.post(
            url, {"original_transaction": tx.id, "amount": 40, "reason": "c"},
            format="json")
        self.assertEqual(r.status_code, 201)
        tx.refresh_from_db()
        self.assertEqual(tx.status, "refunded")

    # --- attendance input validation ---
    def test_check_in_unknown_sport_is_400_not_500(self):
        self.client.force_authenticate(self.owner)
        r = self.client.post(
            f"/api/gym-panel/gyms/{self.gym.id}/attendance/check-in/",
            {"customer_id": self.customer.id, "sport_id": 99999}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_attendance_bad_customer_filter_is_400(self):
        self.client.force_authenticate(self.owner)
        r = self.client.get(
            f"/api/gym-panel/gyms/{self.gym.id}/attendance/?customer_id=abc")
        self.assertEqual(r.status_code, 400)

    # --- coach account creation / takeover ---
    def test_coach_with_login_account_can_be_created(self):
        self.client.force_authenticate(self.owner)
        r = self.client.post(
            f"/api/gym-panel/gyms/{self.gym.id}/coaches/",
            {"full_name": "Coach", "username": "coach1",
             "phone_number": "09123334444", "password": "Str0ng!Pass99"},
            format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertTrue(User.objects.filter(username="coach1").exists())

    def test_weak_coach_password_rejected(self):
        self.client.force_authenticate(self.owner)
        r = self.client.post(
            f"/api/gym-panel/gyms/{self.gym.id}/coaches/",
            {"full_name": "Coach", "username": "coach2",
             "phone_number": "09123335555", "password": "123456"},
            format="json")
        self.assertEqual(r.status_code, 400)

    def test_cannot_reset_credentials_of_account_used_elsewhere(self):
        victim = self.other_owner  # مالک باشگاه دیگر
        coach = GymCoach.objects.create(
            gym=self.gym, user=victim, full_name="V", specialty="x")
        self.client.force_authenticate(self.owner)
        r = self.client.patch(
            f"/api/gym-panel/gyms/{self.gym.id}/coaches/{coach.id}/",
            {"username": "owner2", "phone_number": victim.phone_number,
             "password": "Str0ng!Pass99"}, format="json")
        self.assertEqual(r.status_code, 400)
        victim.refresh_from_db()
        self.assertTrue(victim.check_password(PWD))


class CoachPanelBolaTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.gym = mk_gym("G")
        self.u1 = mk_user("09125000001", "c1", staff=True)
        self.u2 = mk_user("09125000002", "c2", staff=True)
        self.coach1 = GymCoach.objects.create(
            gym=self.gym, user=self.u1, full_name="C1", specialty="x")
        self.coach2 = GymCoach.objects.create(
            gym=self.gym, user=self.u2, full_name="C2", specialty="x")
        GymStaffAccess.objects.create(user=self.u1, gym=self.gym, role="coach")
        GymStaffAccess.objects.create(user=self.u2, gym=self.gym, role="coach")
        self.s1 = CoachStudent.objects.create(
            coach=self.coach1, gym=self.gym, full_name="S1")
        self.s2 = CoachStudent.objects.create(
            coach=self.coach2, gym=self.gym, full_name="S2")
        self.prog = TrainingProgram.objects.create(
            coach=self.coach1, student=self.s1, title="P", year=1404, month=1)

    def test_cannot_reassign_program_to_other_coachs_student(self):
        self.client.force_authenticate(self.u1)
        r = self.client.patch(
            f"/api/gym-panel/coach/gyms/{self.gym.id}/training/{self.prog.id}/",
            {"student": self.s2.id}, format="json")
        self.assertEqual(r.status_code, 403)
        self.prog.refresh_from_db()
        self.assertEqual(self.prog.student_id, self.s1.id)

    def test_cannot_read_other_coachs_program(self):
        self.client.force_authenticate(self.u2)
        r = self.client.get(
            f"/api/gym-panel/coach/gyms/{self.gym.id}/training/{self.prog.id}/")
        self.assertEqual(r.status_code, 404)

    def test_student_cannot_link_foreign_gym_customer(self):
        other_gym = mk_gym("O", "0212")
        foreign = GymCustomer.objects.create(
            gym=other_gym, full_name="F", phone="1", join_date=date.today(),
            source="manual")
        self.client.force_authenticate(self.u1)
        r = self.client.patch(
            f"/api/gym-panel/coach/gyms/{self.gym.id}/students/{self.s1.id}/",
            {"gym_customer": foreign.id}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_student_cannot_link_arbitrary_fitopia_user(self):
        stranger = mk_user("09125000099", "stranger")
        self.client.force_authenticate(self.u1)
        r = self.client.patch(
            f"/api/gym-panel/coach/gyms/{self.gym.id}/students/{self.s1.id}/",
            {"fitopia_user": stranger.id}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_bad_query_params_are_400(self):
        self.client.force_authenticate(self.u1)
        base = f"/api/gym-panel/coach/gyms/{self.gym.id}"
        self.assertEqual(
            self.client.get(f"{base}/training/?year=abc").status_code, 400)
        self.assertEqual(
            self.client.get(f"{base}/analytics/?month=99").status_code, 400)
        cp = f"/api/coach-panel/gyms/{self.gym.id}"
        self.assertEqual(
            self.client.get(f"{cp}/progress/?days=abc").status_code, 400)
        self.assertEqual(
            self.client.get(f"{cp}/workouts/?from=notadate").status_code, 400)
        self.assertEqual(
            self.client.get("/api/coach-panel/me/?gym_id=abc").status_code, 403)

    def test_deactivated_coach_loses_panel_access(self):
        GymCoach.objects.filter(pk=self.coach1.pk).update(is_active=False)
        self.client.force_authenticate(self.u1)
        r = self.client.get(f"/api/gym-panel/coach/gyms/{self.gym.id}/students/")
        self.assertEqual(r.status_code, 403)


class NearbyValidationTests(TestCase):
    def test_nearby_rejects_nan_and_out_of_range(self):
        u = mk_user("09126000001", "nb")
        c = APIClient()
        c.force_authenticate(u)
        for q in ("lat=nan&lon=51", "lat=95&lon=51", "lat=35&lon=inf"):
            self.assertEqual(c.get(f"/api/gym/nearby/?{q}").status_code, 400, q)
        self.assertEqual(c.get("/api/gym/nearby/?lat=35&lon=51&radius=nan").status_code, 200)
