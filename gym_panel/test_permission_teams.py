from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from django.utils import timezone
from gym.models import Gym, GymSportUnit, Sport, SportCategory
from .models import GymStaffAccess, GymPermissionTeam, StaffPermission, AuditLog
from .permissions import effective_permission_codes, ROLE_DEFAULTS
User=get_user_model()

class PermissionTeamTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        def user(n,staff=True):
            return User.objects.create_user(phone_number=f"091244400{n:02}",gender="male",is_staff_user=staff)
        cls.owner=user(1);cls.employee=user(2);cls.other_owner=user(3);cls.delegate=user(4);cls.customer=user(5,False)
        cls.gym=Gym.objects.create(name="Gym A",address="a",phone="021",latitude=1,longitude=1,gender="both")
        cls.other=Gym.objects.create(name="Gym B",address="b",phone="021",latitude=1,longitude=1,gender="both")
        GymStaffAccess.objects.create(user=cls.owner,gym=cls.gym,role="owner")
        GymStaffAccess.objects.create(user=cls.other_owner,gym=cls.other,role="owner")
        cls.grant=GymStaffAccess.objects.create(user=cls.employee,gym=cls.gym,role="manager")
        cls.delegated=GymStaffAccess.objects.create(user=cls.delegate,gym=cls.gym,role="manager",use_role_defaults=False)
        StaffPermission.objects.bulk_create([StaffPermission(staff_access=cls.delegated,code=code) for code in ("employee.view","employee.manage","finance.view","attendance.view")])
        cls.category=SportCategory.objects.create(title="قدرتی",slug="qa-team")
        cls.sport=Sport.objects.create(name="بدنسازی",category=cls.category)
        cls.women=GymSportUnit.objects.create(gym=cls.gym,sport=cls.sport,gender="female")
        cls.men=GymSportUnit.objects.create(gym=cls.gym,sport=cls.sport,gender="male")
        cls.foreign=GymSportUnit.objects.create(gym=cls.other,sport=cls.sport,gender="male")
    def setUp(self):
        self.api=APIClient();self.api.force_authenticate(self.owner)
        self.base=f"/api/gym-panel/gyms/{self.gym.pk}/"
        self.other_base=f"/api/gym-panel/gyms/{self.other.pk}/"
        self.url=self.base+"permission-teams/"
        self.emp=self.base+f"employees/{self.grant.pk}/"
    def create_team(self,codes=None):
        r=self.api.post(self.url,{"name":"تیم پذیرش","codes":codes if codes is not None else ["attendance.view"]},format="json")
        self.assertEqual(r.status_code,201,r.data)
        return r.data["id"]
    def assign(self,pk):
        r=self.api.put(self.emp+"permissions/",{"permission_team_id":pk},format="json")
        self.assertEqual(r.status_code,200,r.data)
        return r
    def test_create_assign_update_archive_keeps_grants_and_history(self):
        team=self.create_team()
        self.assertEqual(self.api.get(self.url).data[0]["member_count"],0)
        self.assign(team)
        self.assertEqual(self.api.get(self.url).data[0]["member_count"],1)
        self.grant.refresh_from_db();self.assertEqual(self.grant.permission_team_id,team)
        self.assertEqual(effective_permission_codes(self.grant),{"attendance.view"})
        self.api.force_authenticate(self.employee)
        self.assertEqual(self.api.get(self.base+"attendance/").status_code,200)
        self.assertEqual(self.api.get(self.base+"finance/reports/").status_code,403)
        self.api.force_authenticate(self.owner)
        self.assertEqual(self.api.patch(self.url+f"{team}/",{"codes":["finance.view","finance.report"]},format="json").status_code,400)
        r=self.api.patch(self.url+f"{team}/",{"codes":["finance.view","finance.report"],"confirm_members":True},format="json")
        self.assertEqual(r.status_code,200,r.data)
        self.grant.refresh_from_db();self.assertEqual(effective_permission_codes(self.grant),{"finance.view","finance.report"})
        self.assertEqual(self.api.delete(self.url+f"{team}/").status_code,204)
        self.grant.refresh_from_db();self.assertIsNone(self.grant.permission_team_id)
        self.assertFalse(self.grant.use_role_defaults)
        self.assertEqual(effective_permission_codes(self.grant),{"finance.view","finance.report"})
        self.assertFalse(GymPermissionTeam.objects.get(pk=team).is_active)
        self.assertEqual(self.api.get(self.url).data,[])
        self.assertTrue(AuditLog.objects.filter(action="permission_team.archive",gym=self.gym).exists())
        self.assertTrue(User.objects.filter(pk=self.employee.pk).exists())
    def test_guard_cross_gym_delegates_invalid_and_conflict(self):
        team=self.create_team(["finance.view"])
        for bad in ({"name":"تیم پذیرش","codes":[]},{"name":"تيم پذیرش","codes":[]},{"name":"bad","codes":["unrecognized"]},{"name":"bad","codes":["finance.view","finance.view"]}):
            self.assertEqual(self.api.post(self.url,bad,format="json").status_code,400,bad)
        self.assertEqual(self.api.get(self.other_base+"permission-teams/").status_code,403)
        self.api.force_authenticate(self.other_owner)
        self.assertEqual(self.api.get(self.other_base+f"permission-teams/{team}/").status_code,404)
        self.api.force_authenticate(self.delegate)
        self.assertEqual(self.api.get(self.url).status_code,403)
        self.assertEqual(self.api.patch(self.url+f"{team}/",{"codes":[]},format="json").status_code,403)
        self.assertEqual(self.api.put(self.emp+"permissions/",{"permission_team_id":team},format="json").status_code,403)
        self.api.force_authenticate(self.owner)
        self.assign(team)
        self.api.force_authenticate(self.delegate)
        self.assertEqual(self.api.put(self.emp+"permissions/",{"codes":[]},format="json").status_code,403)
    def test_create_attach_and_custom_fallback_preserves_unit_scope(self):
        team=self.create_team(["finance.view"])
        self.gym.sport_units_enabled=True;self.gym.save(update_fields=["sport_units_enabled"])
        r=self.api.post(self.base+"employees/",{"user":self.customer.pk,"role":"accountant","permission_mode":"team","permission_team_id":team},format="json")
        self.assertEqual(r.status_code,400,r.data)
        self.assertFalse(GymStaffAccess.objects.filter(user=self.customer,gym=self.gym).exists())
        r=self.api.post(self.base+"employees/",{"user":self.customer.pk,"role":"accountant","permission_mode":"team","permission_team_id":team,
                        "sport_unit_ids":[self.foreign.pk]},format="json")
        self.assertEqual(r.status_code,400,r.data)
        r=self.api.post(self.base+"employees/",{"user":self.customer.pk,"role":"accountant","permission_mode":"team","permission_team_id":team,
                        "sport_unit_ids":[self.women.pk]},format="json")
        self.assertEqual(r.status_code,201,r.data)
        access=GymStaffAccess.objects.get(user=self.customer,gym=self.gym)
        self.assertEqual(access.permission_team_id,team);self.assertEqual(effective_permission_codes(access),{"finance.view"})
        self.customer.refresh_from_db();self.api.force_authenticate(self.customer)
        self.assertEqual(self.api.get(self.base+"fitopia/settlements/").status_code,200)
        self.assertEqual(self.api.get(self.base+"fitopia/settlements/",{"unit_id":self.men.pk}).status_code,403)
        self.assertEqual(self.api.get(self.base+"finance/payments/").status_code,403)
        self.assertEqual(self.api.get(self.url).status_code,403)
        self.api.force_authenticate(self.owner)
        self.assertEqual(self.api.patch(self.url+f"{team}/",{"codes":["attendance.view"],"confirm_members":True},format="json").status_code,200)
        access.refresh_from_db();self.assertEqual(list(access.sport_units.values_list("id",flat=True)),[self.women.pk])
        self.assertEqual(effective_permission_codes(access),{"attendance.view"})
        target=self.base+f"employees/{access.pk}/"
        r=self.api.put(target+"permissions/",{"codes":["finance.view"],"use_role_defaults":False},format="json")
        self.assertEqual(r.status_code,200,r.data)
        access.refresh_from_db();self.assertIsNone(access.permission_team_id)
        self.assertEqual(effective_permission_codes(access),{"finance.view"})
        self.assertEqual(list(access.sport_units.values_list("id",flat=True)),[self.women.pk])
    def test_team_bulk_membership_move_detach_and_stale_guard(self):
        r=self.api.post(self.url,{"name":"Group 1","codes":["attendance.view"],"member_ids":[self.grant.pk,self.delegated.pk]},format="json")
        self.assertEqual(r.status_code,400,r.data)
        r=self.api.post(self.url,{"name":"Group 1","codes":["attendance.view"],"member_ids":[self.grant.pk,self.delegated.pk],"confirm_members":True},format="json")
        self.assertEqual(r.status_code,201,r.data)
        team=r.data["id"];self.assertEqual(r.data["member_count"],2)
        for access in (self.grant,self.delegated):
            access.refresh_from_db();self.assertEqual(access.permission_team_id,team);self.assertEqual(effective_permission_codes(access),{"attendance.view"})
        # Reject stale list, foreign/owner grants, and unconfirmed changes.
        owner_id=GymStaffAccess.objects.get(user=self.owner,gym=self.gym).pk
        foreign_id=GymStaffAccess.objects.get(user=self.other_owner,gym=self.other).pk
        ids=sorted([self.grant.pk,self.delegated.pk])
        for payload in [
            {"member_ids":[self.grant.pk],"expected_member_ids":[],"confirm_members":True},
            {"member_ids":[owner_id],"expected_member_ids":ids,"confirm_members":True},
            {"member_ids":[foreign_id],"expected_member_ids":ids,"confirm_members":True},
            {"member_ids":[self.grant.pk],"expected_member_ids":ids},
        ]:
            self.assertEqual(self.api.patch(self.url+f"{team}/",payload,format="json").status_code,400,payload)
        r=self.api.patch(self.url+f"{team}/",{"member_ids":[self.grant.pk],"expected_member_ids":ids,"confirm_members":True},format="json")
        self.assertEqual(r.status_code,200,r.data)
        self.delegated.refresh_from_db();self.assertIsNone(self.delegated.permission_team_id)
        self.assertEqual(effective_permission_codes(self.delegated),{"attendance.view"})
        r=self.api.post(self.url,{"name":"Group 2","codes":["finance.view"],"member_ids":[self.grant.pk],"confirm_members":True},format="json")
        self.assertEqual(r.status_code,201,r.data)
        self.grant.refresh_from_db();self.assertEqual(self.grant.permission_team_id,r.data["id"])
        self.assertEqual(effective_permission_codes(self.grant),{"finance.view"})
        self.assertEqual(self.api.get(self.url+f"{team}/").data["member_ids"],[])

    def test_pending_setup_inactive_staff_no_broad_reactivation(self):
        if not hasattr(GymStaffAccess,"onboarding_unit_scope"):
            self.skipTest("Independent onboarding migration not yet merged.")
        # Existing staff retain pre-existing legacy scope. New staff, even
        # initially inactive without a unit, never gain broad access.
        owner=GymStaffAccess.objects.get(user=self.owner,gym=self.gym)
        owner.units_completed_at=timezone.now()
        owner.save(update_fields=["units_completed_at"])
        self.women.owner_setup_pending=True;self.women.is_active=False
        self.women.save(update_fields=["owner_setup_pending","is_active"])
        self.assertEqual(self.api.post(self.base+"employees/",{"user":self.customer.pk,"role":"staff"},format="json").status_code,400)
        r=self.api.post(self.base+"employees/",{"user":self.customer.pk,"role":"staff","is_active":False},format="json")
        self.assertEqual(r.status_code,201,r.data)
        access=GymStaffAccess.objects.get(user=self.customer,gym=self.gym)
        self.assertTrue(access.onboarding_unit_scope)
        target=self.base+f"employees/{access.pk}/"
        self.assertEqual(self.api.patch(target,{"is_active":True},format="json").status_code,400)
        self.assertEqual(self.api.patch(target,{"is_active":True,"sport_unit_ids":[self.women.pk]},format="json").status_code,200)
        access.refresh_from_db();self.assertTrue(access.onboarding_unit_scope)
        self.customer.refresh_from_db()
        from gym.sport_units import scoped_units
        self.assertFalse(scoped_units(self.customer,self.gym.pk).exists())
        self.api.force_authenticate(self.customer)
        self.assertEqual(self.api.get(self.base+"members/").status_code,403)
        self.api.force_authenticate(self.owner)
        # Explicitly reassigning an existing legacy grant to pending unit
        # opts that grant into scoped mode before activation.
        self.assertFalse(self.grant.onboarding_unit_scope)
        self.assertEqual(self.api.patch(self.emp,{"sport_unit_ids":[self.women.pk]},format="json").status_code,200)
        self.grant.refresh_from_db();self.assertTrue(self.grant.onboarding_unit_scope)
        self.assertFalse(scoped_units(self.employee,self.gym.pk).exists())

    def test_existing_grants_preserved_and_inline_custom_modes(self):
        self.assertEqual(effective_permission_codes(self.grant),ROLE_DEFAULTS["manager"])
        self.assertIsNone(self.grant.permission_team_id)
        r=self.api.patch(self.emp,{"permission_mode":"custom","custom_permission_codes":[]},format="json")
        self.assertEqual(r.status_code,200,r.data)
        self.grant.refresh_from_db();self.assertFalse(self.grant.use_role_defaults);self.assertEqual(effective_permission_codes(self.grant),set())
        self.assertEqual(self.api.patch(self.emp,{"permission_mode":"default"},format="json").status_code,200)
        self.grant.refresh_from_db();self.assertEqual(effective_permission_codes(self.grant),ROLE_DEFAULTS["manager"])
