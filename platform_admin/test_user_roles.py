from django.test import TestCase, Client
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.contrib.admin.models import LogEntry
from gym.models import Gym, GymSportUnit, Sport, SportCategory, GymCoach
from gym_panel.models import GymStaffAccess, StaffPermission
from gym_panel.permissions import effective_permission_codes, user_has_perm
from coach_panel.models import CoachProfile
from . import test_gym_admin_extended as editor_tests

User = get_user_model()

class RoleDirectoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin=User.objects.create_superuser(phone_number="09120009301",password="StrongSample!7792")
        cls.operator=User.objects.create_user(phone_number="09120009302",gender="male",is_staff=True)
        cls.owner=User.objects.create_user(phone_number="09120009303",gender="male",is_staff_user=True)
        cls.customer=User.objects.create_user(phone_number="09120009304",gender="female")
        cls.coach=User.objects.create_user(phone_number="09120009305",gender="male")
        cls.employee=User.objects.create_user(phone_number="09120009306",gender="female",is_staff_user=True)
        cls.gym=Gym.objects.create(name="مجموعه الف",address="تهران",phone="02100000000",latitude=35,longitude=51,gender="both",sport_units_enabled=True)
        cls.other=Gym.objects.create(name="مجموعه ب",address="تهران",phone="02100000000",latitude=35,longitude=51,gender="both")
        cls.sport=Sport.objects.create(name="بدنسازی",category=SportCategory.objects.create(title="قدرتی",slug="qa-strength"))
        cls.women=GymSportUnit.objects.create(gym=cls.gym,sport=cls.sport,gender="female")
        cls.men=GymSportUnit.objects.create(gym=cls.gym,sport=cls.sport,gender="male")
        cls.foreign=GymSportUnit.objects.create(gym=cls.other,sport=cls.sport,gender="male")
        cls.access=GymStaffAccess.objects.create(user=cls.owner,gym=cls.gym,role="owner")
        cls.staff=GymStaffAccess.objects.create(user=cls.employee,gym=cls.gym,role="accountant")
        cls.staff.sport_units.add(cls.women)
        CoachProfile.objects.create(user=cls.coach,handle="qa-coach",display_name="مدرس")

    def setUp(self):
        self.client.force_login(self.admin)

    def test_role_tabs_actual_relationships_and_overlap(self):
        url=reverse("platform_admin:users_list")
        expected={"owner":{self.owner.pk},"customer":{self.customer.pk},"coach":{self.coach.pk},
                  "employee":{self.employee.pk},"staff":{self.admin.pk,self.operator.pk}}
        for key,ids in expected.items():
            r=self.client.get(url,{"role":key})
            self.assertEqual(r.status_code,200)
            self.assertEqual({u.pk for u in r.context["page_obj"]},ids,key)
        self.assertContains(self.client.get(url),"کارکنان باشگاه")
        GymStaffAccess.objects.create(user=self.owner,gym=self.other,role="coach",is_active=False)
        self.assertEqual({u.pk for u in self.client.get(url,{"role":"coach"}).context["page_obj"]},{self.owner.pk,self.coach.pk})
        from subscriptions.models import Plan, UserSubscription
        from django.utils import timezone
        plan=Plan.objects.create(name="پلن تست",price=1000,duration_days=30,token_count=5)
        UserSubscription.objects.create(user=self.owner,plan=plan,end_date=timezone.now(),tokens_total=5,paid_amount=1000)
        self.assertEqual({u.pk for u in self.client.get(url,{"role":"customer"}).context["page_obj"]},{self.owner.pk,self.customer.pk})

    def test_assign_owner_preserves_identity_and_reports_relationship(self):
        url=reverse("platform_admin:user_detail",args=[self.customer.pk])
        r=self.client.get(url,{"gym_id":self.gym.pk})
        self.assertContains(r,"ایجاد دسترسی")
        old_pw=self.customer.password
        data={"action":"assign_gym","gym_id":self.gym.pk,"role":"owner","is_active":"on","use_role_defaults":"default"}
        self.assertRedirects(self.client.post(url,data),url)
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.is_staff_user); self.assertFalse(self.customer.is_staff); self.assertEqual(self.customer.password,old_pw)
        grant=self.customer.gym_accesses.get(gym=self.gym)
        self.assertEqual(grant.role,"owner")
        self.assertTrue(user_has_perm(self.customer,self.gym.pk,"employee.manage"))
        self.assertEqual(LogEntry.objects.filter(object_id=grant.pk,change_message="تنظیم نقش، مجوزها و واحدهای ورزشی").count(),1)
        self.assertContains(self.client.get(url),self.gym.name)
        self.assertEqual(self.client.post(url,data).status_code,302)
        self.assertEqual(self.customer.gym_accesses.count(),1)

    def test_custom_permissions_and_unit_isolation(self):
        url=reverse("platform_admin:gym_staff_edit",args=[self.staff.pk])
        self.assertContains(self.client.get(url),"مجوزهای سفارشی")
        data={"membership_fields":"1","full_name":"حسابدار","role":"accountant","is_active":"on",
              "use_role_defaults":"custom","permissions":["finance.view","finance.report"],"sport_units":[self.women.pk]}
        self.assertEqual(self.client.post(url,data).status_code,302)
        self.staff.refresh_from_db()
        self.assertEqual(effective_permission_codes(self.staff),{"finance.view","finance.report"})
        self.assertTrue(user_has_perm(self.employee,self.gym.pk,"finance.view",unit_scoped=True))
        self.assertFalse(user_has_perm(self.employee,self.gym.pk,"finance.view"))
        self.assertFalse(user_has_perm(self.employee,self.other.pk,"finance.view",unit_scoped=True))
        from gym.sport_units import user_has_unit_access
        self.assertTrue(user_has_unit_access(self.employee,self.gym.pk,self.sport.pk,"female"))
        self.assertFalse(user_has_unit_access(self.employee,self.gym.pk,self.sport.pk,"male"))
        from rest_framework.test import APIClient
        api=APIClient();api.force_authenticate(self.employee)
        base=f"/api/gym-panel/gyms/{self.gym.pk}/"
        self.assertEqual(api.get(base+"fitopia/settlements/").status_code,200)
        visits=api.get(base+"fitopia/visits/")
        self.assertEqual(visits.status_code,200)
        self.assertFalse(visits.json()["can_view_attendance"])
        self.assertEqual(visits.json()["results"],[])
        self.assertEqual(api.get(base+"fitopia/settlements/",{"unit_id":self.men.pk}).status_code,403)
        for endpoint in ("finance/transactions/","finance/payments/","members/","courses/","employees/","attendance/","coaches/"):
            self.assertEqual(api.get(base+endpoint).status_code,403,endpoint)
        self.assertContains(self.client.get(reverse("platform_admin:user_detail",args=[self.employee.pk])),"دسترسی عملیاتی فعلی")
        for bad in ({"sport_units":[self.foreign.pk]},{"sport_units":[]},{"use_role_defaults":"default"}):
            self.assertEqual(self.client.post(url,{**data,**bad}).status_code,200,bad)
        self.staff.refresh_from_db();self.assertEqual(list(self.staff.sport_units.values_list("id",flat=True)),[self.women.pk])
        self.assertEqual(self.client.post(url,{**data,"permissions":[]}).status_code,302)
        self.staff.refresh_from_db();self.assertEqual(effective_permission_codes(self.staff),set())
        self.assertFalse(user_has_perm(self.employee,self.gym.pk,"finance.view",unit_scoped=True))

    def test_scope_and_admin_guard_csrf(self):
        url=reverse("platform_admin:user_detail",args=[self.operator.pk])
        data={"action":"assign_gym","gym_id":self.gym.pk,"role":"owner","is_active":"on","use_role_defaults":"default"}
        self.assertEqual(self.client.post(url,data).status_code,200)
        self.assertFalse(self.operator.gym_accesses.exists())
        c=Client(enforce_csrf_checks=True);c.force_login(self.admin)
        self.assertEqual(c.post(reverse("platform_admin:user_detail",args=[self.customer.pk]),data).status_code,403)
        self.client.force_login(self.employee)
        self.assertEqual(self.client.get(reverse("platform_admin:users_list")).status_code,302)
        self.assertEqual(self.client.post(reverse("platform_admin:user_detail",args=[self.customer.pk]),data).status_code,302)
        self.assertFalse(self.customer.gym_accesses.exists())

class OptionalStaffAutofillTests(TestCase):
    setUpTestData=classmethod(editor_tests.GymEditorTests.setUpTestData.__func__)
    setUp=editor_tests.GymEditorTests.setUp
    payload=editor_tests.GymEditorTests.payload
    assert_saved=editor_tests.GymEditorTests.assert_saved

    def test_optional_autofill_ignored_when_not_enabled(self):
        data=self.payload()
        data.update(staff_editor_present="True",staff_username="autofilled",staff_password="WrongShort",
                    staff_phone=self.admin.phone_number)
        gym=self.assert_saved(self.client.post(reverse("platform_admin:gym_create"),data))
        self.assertFalse(gym.staff_accesses.exists())
        self.assertTrue(self.admin.is_superuser)

    def test_explicit_existing_account_attach(self):
        data=self.payload()
        data.update(staff_editor_present="True",staff_editor_enabled="on",staff_phone=self.existing.phone_number,staff_role="owner")
        gym=self.assert_saved(self.client.post(reverse("platform_admin:gym_create"),data))
        self.assertEqual(gym.staff_accesses.get().role,"owner")
        self.existing.refresh_from_db()
        self.assertTrue(self.existing.is_staff_user)
        self.assertFalse(self.existing.is_staff)
