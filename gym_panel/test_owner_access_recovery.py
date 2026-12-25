from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import PhoneOTP
from gym.models import Gym, GymSportUnit, Sport, SportCategory
from gym_panel.models import GymStaffAccess, StaffPermission, GymCustomer, GymVisit
from gym_panel.permissions import ROLE_DEFAULTS, user_has_perm
from realtime.auth import make_ticket, user_from_ticket, user_from_access_token
from users.models import User

PWD = "StrongClubPass#423"
NEW = "ChangedClubPass!634"
AUTH = "/api/gym-panel/auth/"
OTP = PhoneOTP.PURPOSE_GYM_RESET


@override_settings(OTP_DEV_FIXED_CODE="11111", OTP_DEV_CODE_ALLOWED=True, OTP_STORE="db")
class GymRecoveryTests(TestCase):
    def setUp(self):
        cache.clear()
        self.c = APIClient()
        self.gym = Gym.objects.create(name="Gym A", address="a", phone="1", latitude=1, longitude=1)
        self.owner = User.objects.create_user(phone_number="09177770001", password=PWD, gender="male", is_staff_user=True)
        self.grant = GymStaffAccess.objects.create(user=self.owner, gym=self.gym, role="owner")

    def send(self, phone=None):
        return self.c.post(AUTH + "password/forgot/", {"phone_number": phone or self.owner.phone_number}, format="json")

    def reset(self, code="11111", new=NEW, phone=None):
        return self.c.post(AUTH + "password/reset/", {"phone_number": phone or self.owner.phone_number,
                        "otp_code": code, "new_password": new, "confirm_password": new}, format="json")

    def login(self, password=PWD):
        return self.c.post(AUTH + "login/", {"username": self.owner.phone_number, "password": password}, format="json")

    def test_owner_phone_recovery_revokes_access_refresh_and_websocket_ticket(self):
        first = self.login()
        self.assertEqual(first.status_code, 200, first.data)
        old = first.data["tokens"]
        ticket = make_ticket(self.owner)
        self.assertTrue(user_from_ticket(ticket))
        self.assertTrue(user_from_access_token(old["access"]))
        sent = self.send("+989177770001")
        self.assertEqual(sent.status_code, 200)
        self.assertEqual(sent.data["code_length"], 5)
        self.assertEqual(self.reset("۱۱۱۱۱").status_code, 200)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password(NEW))
        self.assertEqual(self.owner.credential_version, 1)
        self.assertFalse(user_from_ticket(ticket))
        self.assertFalse(user_from_access_token(old["access"]))
        stale = APIClient()
        stale.credentials(HTTP_AUTHORIZATION="Bearer " + old["access"])
        self.assertEqual(stale.get("/api/gym-panel/gyms/").status_code, 401)
        self.assertEqual(stale.post("/api/accounts/token/refresh/", {"refresh": old["refresh"]}, format="json").status_code, 401)
        self.assertEqual(self.login().status_code, 401)
        new_login = self.login(NEW)
        self.assertEqual(new_login.status_code, 200, new_login.data)
        fresh = APIClient()
        fresh.credentials(HTTP_AUTHORIZATION="Bearer " + new_login.data["tokens"]["access"])
        self.assertEqual(fresh.get("/api/gym-panel/gyms/").status_code, 200)
        self.assertEqual(fresh.post("/api/accounts/token/refresh/", {"refresh": new_login.data["tokens"]["refresh"]}, format="json").status_code, 200)
        self.assertEqual(self.reset(new="Different#7788").status_code, 400)

    def test_identical_forgot_for_unknown_inactive_athlete_platform_and_cooldown(self):
        athlete = User.objects.create_user(phone_number="09177770002", password=PWD, gender="female")
        inactive = User.objects.create_user(phone_number="09177770003", password=PWD, gender="female", is_staff_user=True, is_active=False)
        platform = User.objects.create_user(phone_number="09177770004", password=PWD, gender="female", is_staff_user=True, is_staff=True)
        for u in (inactive, platform):
            GymStaffAccess.objects.create(user=u, gym=self.gym, role="owner")
        expected = self.send().data
        self.assertEqual(self.send().data, expected)
        for phone in (athlete.phone_number, inactive.phone_number, platform.phone_number, "09177770099"):
            r = self.send(phone)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.data, expected)
            self.assertEqual(self.reset(phone=phone).status_code, 400)
        self.assertEqual(PhoneOTP.objects.filter(purpose=OTP).count(), 1)

    def test_attempts_expiry_and_purpose_separation(self):
        self.assertEqual(self.send().status_code, 200)
        generic = self.c.post("/api/accounts/password/reset/", {"phone_number": self.owner.phone_number,
                    "otp_code": "11111", "new_password": NEW, "confirm_password": NEW}, format="json")
        self.assertEqual(generic.status_code, 400)
        for _ in range(5):
            self.assertEqual(self.reset("99999").status_code, 400)
        row = PhoneOTP.objects.get(purpose=OTP)
        self.assertEqual(row.attempts, 5)
        self.assertEqual(self.reset().status_code, 400)
        PhoneOTP.objects.filter(purpose=OTP).update(attempts=0, expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.reset().status_code, 400)

    def test_grant_revocation_between_issuance_and_reset(self):
        self.send()
        self.grant.is_active = False
        self.grant.save(update_fields=["is_active"])
        self.assertEqual(self.reset().status_code, 400)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password(PWD))
        self.assertEqual(self.login().status_code, 403)

    def test_new_password_validation_and_resend(self):
        self.send()
        self.assertEqual(self.reset(new="12345678").status_code, 400)
        self.assertEqual(self.reset().status_code, 200)
        PhoneOTP.objects.filter(purpose=OTP).update(created_at=timezone.now() - timedelta(seconds=70))
        self.assertEqual(self.send().status_code, 200)
        self.assertEqual(PhoneOTP.objects.filter(purpose=OTP).count(), 2)
        self.assertEqual(PhoneOTP.objects.filter(purpose=OTP, consumed_at__isnull=True).count(), 1)

    @override_settings(OTP_DEV_CODE_ALLOWED=False, OTP_TEST_CODE="11111", OTP_TEST_PHONES=["09177770001"])
    def test_privileged_test_phone_not_bypassed_when_production_dev_disabled(self):
        # No live SMS: intercept the outgoing message and assert it is random.
        with patch("accounts.otp.secrets.choice", return_value="7"), patch("accounts.otp.send_sms") as send_sms:
            self.send()
            send_sms.assert_called_once()
            self.assertEqual(send_sms.call_args.kwargs["code"], "77777")
            self.assertEqual(send_sms.call_args.kwargs["purpose"], OTP)
        self.assertEqual(self.reset("11111").status_code, 400)
        self.assertEqual(self.reset("77777").status_code, 200)

    @override_settings(OTP_DEV_CODE_ALLOWED=False, SMS_BACKEND="accounts.sms.console_backend")
    def test_unavailable_sender_no_usable_otp_and_generic_response(self):
        r = self.send()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.send("09177770099").data, r.data)
        self.assertFalse(PhoneOTP.objects.filter(purpose=OTP, consumed_at__isnull=True).exists())


    def test_hourly_phone_cap_and_recovery_bound_to_credential_version(self):
        for i in range(6):
            self.assertEqual(self.send().status_code, 200)
            PhoneOTP.objects.filter(purpose=OTP).update(created_at=timezone.now() - timedelta(seconds=70))
        self.assertEqual(PhoneOTP.objects.filter(purpose=OTP).count(), 6)
        self.assertEqual(self.send().status_code, 200)
        self.assertEqual(PhoneOTP.objects.filter(purpose=OTP).count(), 6)
        # Another legitimate recovery/password administrator action invalidates the OTP.
        User.objects.filter(pk=self.owner.pk).update(credential_version=1)
        self.assertEqual(self.reset().status_code, 400)


class EmployeePermissionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.gym = Gym.objects.create(name="Gym A", address="a", phone="1", latitude=1, longitude=1)
        self.other = Gym.objects.create(name="Gym B", address="b", phone="2", latitude=2, longitude=2)
        self.owner, self.rec, self.manager, self.accountant = [
            User.objects.create_user(phone_number=f"0917333000{i}", password=PWD, gender="male", is_staff_user=True)
            for i in range(1, 5)
        ]
        self.grant_owner = GymStaffAccess.objects.create(user=self.owner, gym=self.gym, role="owner")
        self.grant_rec = GymStaffAccess.objects.create(user=self.rec, gym=self.gym, role="receptionist")
        self.grant_manager = GymStaffAccess.objects.create(user=self.manager, gym=self.gym, role="manager")
        self.grant_accountant = GymStaffAccess.objects.create(user=self.accountant, gym=self.gym, role="accountant")
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.base = f"/api/gym-panel/gyms/{self.gym.pk}/"
        self.employees = self.base + "employees/"
        self.rec_url = self.employees + f"{self.grant_rec.pk}/"

    def test_empty_custom_set_denies_and_can_restore_defaults(self):
        url = self.rec_url + "permissions/"
        before = self.api.get(url)
        self.assertEqual(before.status_code, 200)
        self.assertEqual(set(before.data["effective_permissions"]), ROLE_DEFAULTS["receptionist"])
        reply = self.api.put(url, {"codes": [], "use_role_defaults": False}, format="json")
        self.assertEqual(reply.status_code, 200, reply.data)
        self.assertEqual(reply.data["effective_permissions"], [])
        self.api.force_authenticate(self.rec)
        access = self.api.get("/api/gym-panel/gyms/").data[0]
        self.assertEqual(access["effective_permissions"], [])
        self.assertFalse(access["use_role_defaults"])
        for endpoint in ("attendance/", "members/", "customers/", "courses/", "single-sessions/",
                         "prices/", "offerings/", "coaches/", "change-requests/list/", "audit-logs/", "finance/reports/"):
            self.assertEqual(self.api.get(self.base + endpoint).status_code, 403, endpoint)
        self.api.force_authenticate(self.owner)
        restored = self.api.put(url, {"codes": [], "use_role_defaults": True}, format="json")
        self.assertEqual(restored.status_code, 200, restored.data)
        self.assertEqual(set(restored.data["effective_permissions"]), ROLE_DEFAULTS["receptionist"])

    def test_nonowners_cannot_read_employee_detail_or_escalate_permissions(self):
        self.api.force_authenticate(self.rec)
        self.assertEqual(self.api.get(self.rec_url).status_code, 403)
        self.assertEqual(self.api.get(self.rec_url + "permissions/").status_code, 403)
        StaffPermission.objects.bulk_create([StaffPermission(staff_access=self.grant_manager, code=c)
                                             for c in ("employee.view", "employee.manage", "attendance.view")])
        self.api.force_authenticate(self.manager)
        detail = self.employees + f"{self.grant_accountant.pk}/"
        self.assertEqual(self.api.put(detail + "permissions/", {"codes": ["finance.view"]}, format="json").status_code, 403)
        self.assertEqual(self.api.patch(detail, {"is_active": False}, format="json").status_code, 403)
        new_user = User.objects.create_user(phone_number="09173330008", password=PWD, gender="male")
        self.assertEqual(self.api.post(self.employees, {"user": new_user.pk, "role": "accountant"}, format="json").status_code, 403)
        self.assertEqual(self.api.put(self.employees + f"{self.grant_manager.pk}/permissions/", {"codes": []}, format="json").status_code, 403)

    def test_owner_cannot_revoke_self_and_delete_revokes_only_this_grant(self):
        own = self.employees + f"{self.grant_owner.pk}/"
        self.assertEqual(self.api.patch(own, {"is_active": False}, format="json").status_code, 403)
        self.assertEqual(self.api.delete(own).status_code, 403)
        other = GymStaffAccess.objects.create(user=self.rec, gym=self.other, role="receptionist")
        self.assertEqual(self.api.delete(self.rec_url).status_code, 204)
        self.grant_rec.refresh_from_db()
        other.refresh_from_db()
        self.assertFalse(self.grant_rec.is_active)
        self.assertTrue(other.is_active)
        self.assertTrue(User.objects.get(pk=self.rec.pk).is_active)

    def test_grant_validity_window_and_cross_gym(self):
        today = timezone.localdate()
        self.assertEqual(self.api.patch(self.rec_url, {"start_date": str(today), "end_date": str(today-timedelta(days=1))}, format="json").status_code, 400)
        self.assertEqual(self.api.patch(self.rec_url, {"end_date": str(today-timedelta(days=1))}, format="json").status_code, 200)
        self.api.force_authenticate(self.rec)
        self.assertEqual(self.api.get(self.base + "attendance/").status_code, 403)
        self.assertEqual(self.api.get("/api/gym-panel/gyms/").data, [])
        self.assertEqual(self.api.get(f"/api/gym-panel/gyms/{self.other.pk}/employees/").status_code, 403)

    def test_invalid_codes_duplicates_and_default_owner_prevention(self):
        url = self.rec_url + "permissions/"
        for body in ({"codes": ["fake"]}, {"codes": ["attendance.view", "attendance.view"]},
                     {"codes": ["attendance.view"], "use_role_defaults": True}):
            self.assertEqual(self.api.put(url, body, format="json").status_code, 400, body)
        new_user = User.objects.create_user(phone_number="09173330009", password=PWD, gender="male")
        result = self.api.post(self.employees, {"user": new_user.pk}, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(result.data["role"], "staff")

    def test_explicit_units_isolate_legacy_wide_endpoints_and_validated_owner_assignment(self):
        sport = Sport.objects.create(name="Fitness", category=SportCategory.objects.create(title="Fitness", slug="fit-test"))
        self.gym.sport_units_enabled = True
        self.gym.save(update_fields=["sport_units_enabled"])
        m = GymSportUnit.objects.create(gym=self.gym, sport=sport, gender="male")
        f = GymSportUnit.objects.create(gym=self.gym, sport=sport, gender="female")
        foreign = GymSportUnit.objects.create(gym=self.other, sport=sport, gender="male")
        self.assertEqual(self.api.patch(self.rec_url, {"sport_unit_ids": [foreign.pk]}, format="json").status_code, 400)
        updated = self.api.patch(self.rec_url, {"sport_unit_ids": [m.pk]}, format="json")
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertTrue(updated.data["unit_scoped"])
        self.assertEqual(updated.data["sport_unit_ids"], [m.pk])
        self.api.force_authenticate(self.rec)
        x = self.api.get("/api/gym-panel/gyms/").data[0]
        self.assertTrue(x["unit_scoped"])
        self.assertEqual(x["sport_unit_ids"], [m.pk])
        self.assertFalse(user_has_perm(self.rec, self.gym.pk, "attendance.view"))
        self.assertTrue(user_has_perm(self.rec, self.gym.pk, "attendance.view", unit_scoped=True))
        self.assertFalse(user_has_perm(self.rec, self.gym.pk, "finance.view", unit_scoped=True))
        for endpoint in ("members/", "attendance/", "customers/", "courses/", "finance/reports/", "prices/", "coaches/", "employees/"):
            self.assertEqual(self.api.get(self.base + endpoint).status_code, 403, endpoint)
        from gym.sport_units import user_has_unit_access
        self.assertTrue(user_has_unit_access(self.rec, self.gym.pk, sport.pk, "male"))
        self.assertFalse(user_has_unit_access(self.rec, self.gym.pk, sport.pk, "female"))
        self.assertTrue(user_has_unit_access(self.owner, self.gym.pk, sport.pk, "female"))


    def test_fitopia_records_never_in_manual_crud_or_attendance(self):
        athlete = User.objects.create_user(phone_number="09173339999", password=PWD, gender="female")
        manual = GymCustomer.objects.create(gym=self.gym, full_name="Manual", phone="09173339998", source="manual", join_date=timezone.localdate())
        token_user = GymCustomer.objects.create(gym=self.gym, full_name="Fitopia", phone=athlete.phone_number,
                                               source="token", fitopia_user=athlete, join_date=timezone.localdate())
        fitopia_visit = GymVisit.objects.create(gym=self.gym, source="token", customer=token_user, guest_name="Fitopia",
                                               is_open=True)
        direct = GymVisit.objects.create(gym=self.gym, source="manual", customer=manual, guest_name="Manual")
        for path in ("members/", "customers/"):
            response = self.api.get(self.base + path)
            rows = response.data.get("results", []) if isinstance(response.data, dict) else response.data
            self.assertEqual([x["id"] for x in rows], [manual.pk], (path, response.data))
            target = self.base + path + f"{token_user.pk}/"
            self.assertEqual(self.api.get(target).status_code, 404)
            self.assertEqual(self.api.patch(target, {"full_name": "Overwrite"}, format="json").status_code, 404)
            self.assertEqual(self.api.delete(target).status_code, 404)
        forged = self.api.patch(self.base + f"members/{manual.pk}/", {"fitopia_user": athlete.pk}, format="json")
        self.assertEqual(forged.status_code, 400)
        attendance = self.api.get(self.base + "attendance/")
        rows = attendance.data.get("results", []) if isinstance(attendance.data, dict) else attendance.data
        self.assertEqual([x["id"] for x in rows], [direct.pk])
        self.assertEqual(self.api.get(self.base + "attendance/stats/").data["total_visits"], 1)
        self.assertEqual(self.api.post(self.base + "attendance/check-in/", {"customer_id": token_user.pk}, format="json").status_code, 404)
        self.assertEqual(self.api.post(self.base + "attendance/check-out/", {"visit_id": fitopia_visit.pk}, format="json").status_code, 404)
        self.assertTrue(GymCustomer.objects.filter(pk=token_user.pk).exists())
        self.assertTrue(GymVisit.objects.get(pk=fitopia_visit.pk).is_open)

    def test_manual_customer_history_protected_but_empty_record_deletable(self):
        used = GymCustomer.objects.create(gym=self.gym, full_name="Used", phone="09173339991",
                                           source="manual", join_date=timezone.localdate())
        fresh = GymCustomer.objects.create(gym=self.gym, full_name="Fresh", phone="09173339992",
                                            source="manual", join_date=timezone.localdate())
        GymVisit.objects.create(gym=self.gym, customer=used, source="manual")
        for path in ("members/", "customers/"):
            self.assertEqual(self.api.delete(self.base + path + f"{used.pk}/").status_code, 400)
        self.assertTrue(GymCustomer.objects.filter(pk=used.pk).exists())
        self.assertEqual(self.api.delete(self.base + f"members/{fresh.pk}/").status_code, 204)
        self.assertFalse(GymCustomer.objects.filter(pk=fresh.pk).exists())
