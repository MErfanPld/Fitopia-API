from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from gym.models import Gym, GymSportUnit, Sport, SportCategory
from gym.sport_units import admission_terms, scoped_units, unit_visit_filter
from gym_panel.models import GymStaffAccess, GymVisit
from subscriptions.models import Plan, UserSubscription
from tokens.models import GymToken
from users.models import User


class SportUnitTests(TestCase):
    def setUp(self):
        cache.clear()
        cat = SportCategory.objects.create(title="تست", slug="qa-sport-units")
        self.fit = Sport.objects.create(name="بدنسازی", category=cat)
        self.pool = Sport.objects.create(name="شنا", category=cat)
        self.other_sport = Sport.objects.create(name="فوتبال", category=cat)
        self.gym = Gym.objects.create(name="مجتمع تست", address="QA", phone="1", latitude=35.1, longitude=51.2,
                                      agreed_visit_price=77777, gender="both", sport_units_enabled=True)
        self.gym.sports.add(self.fit,self.pool,self.other_sport)
        self.other = Gym.objects.create(name="مجموعه دیگر", address="QA", phone="1", latitude=35.1, longitude=51.2, sport_units_enabled=True)
        self.men = self.unit(self.gym,self.fit,"male",111111,quiet_price_1=55555)
        self.women = self.unit(self.gym,self.fit,"female",222222)
        self.women_pool = self.unit(self.gym,self.pool,"female",333333)
        self.off = self.unit(self.gym,self.other_sport,"male",444444,is_active=False)
        self.other_unit = self.unit(self.other,self.fit,"male",9999)
        self.owner = self.user("09100007401","male",staff=True)
        self.owner_access = GymStaffAccess.objects.create(user=self.owner, gym=self.gym, role="owner")
        self.manager = self.user("09100007402","female",staff=True)
        self.manager_access = GymStaffAccess.objects.create(user=self.manager,gym=self.gym,role="manager")
        self.manager_access.sport_units.add(self.women)
        self.athlete = self.user("09100007403","female")
        self.plan = Plan.objects.create(name="پلن تست", price=200, token_count=4, duration_days=30)
        self.plan.gyms.add(self.gym)
        self.plan.sport_access.create(gym=self.gym,sport=self.fit)
        self.sub = UserSubscription.objects.create(user=self.athlete, plan=self.plan,
             tokens_total=4, paid_amount=200, end_date=timezone.now()+timedelta(days=20))
        self.base = f"/api/gym-panel/gyms/{self.gym.pk}/"
        self.client = APIClient()

    @staticmethod
    def user(phone, gender, staff=False):
        return User.objects.create_user(phone_number=phone, gender=gender, password="TestPass123!", is_staff_user=staff)

    def unit(self,gym,sport,gender,price,**extra):
        data = dict(gym=gym,sport=sport,gender=gender,work_days="0,1,2,3,4,5,6",
                    open_time=time(0),close_time=time(23,59),visit_price=price,session_price=100,monthly_price=200,
                    manager_name="Private manager", manager_phone="Private phone")
        data.update(extra)
        u=GymSportUnit(**data); u.full_clean(); u.save(); return u

    def when(self,y,m,d,h,mi=0):
        return datetime(y,m,d,h,mi,tzinfo=ZoneInfo("Asia/Tehran"))

    def test_exact_unit_pricing_and_authority(self):
        at=self.when(2026,12,25,11)
        self.men.quiet_start_1=time(10); self.men.quiet_end_1=time(12); self.men.full_clean(); self.men.save()
        self.assertEqual(admission_terms(self.gym,self.fit.pk,"male",at).price,55555)
        self.assertEqual(admission_terms(self.gym,self.fit.pk,"female",at).price,222222)
        self.assertEqual(admission_terms(self.gym,self.pool.pk,"female",at).price,333333)
        self.assertFalse(admission_terms(self.gym,self.pool.pk,"male",at).allowed)
        self.assertFalse(admission_terms(self.gym,self.other_sport.pk,"male",at).allowed)
        # Disabling the last active unit must never fall back to legacy prices.
        self.gym.sport_units.update(is_active=False)
        self.assertFalse(admission_terms(self.gym,self.fit.pk,"male",at).allowed)

    def test_open_hours_override_and_overnight(self):
        self.men.work_days="4"; self.men.open_time=time(20);self.men.close_time=time(2)
        self.men.quiet_start_1=time(22);self.men.quiet_end_1=time(1)
        self.men.full_clean();self.men.save()
        # Dec 24 2026 Thursday, Fri morning is a carryover.
        self.assertTrue(admission_terms(self.gym,self.fit.pk,"male",self.when(2026,12,25,0,30)).allowed)
        self.assertEqual(admission_terms(self.gym,self.fit.pk,"male",self.when(2026,12,25,0,30)).price,55555)
        self.assertFalse(admission_terms(self.gym,self.fit.pk,"male",self.when(2026,12,25,2)).allowed)
        self.men.day_overrides=[{"weekday":5,"is_closed":True}]
        self.men.full_clean();self.men.save()
        self.assertFalse(admission_terms(self.gym,self.fit.pk,"male",self.when(2026,12,25,0,30)).allowed)

    def test_legacy_not_rewritten(self):
        gym=Gym.objects.create(name="Legacy",address="QA",phone="2",latitude=35.1,longitude=51.2,agreed_visit_price=987)
        self.assertEqual(admission_terms(gym,self.fit.pk,"male").price,987)

    def test_validation(self):
        self.men.quiet_start_1=time(10); self.men.quiet_end_1=None
        with self.assertRaises(ValidationError): self.men.full_clean()
        self.men.quiet_start_1=None; self.men.day_overrides=[{"weekday":0,"is_closed":False}]
        with self.assertRaises(ValidationError): self.men.full_clean()

    def test_public_allowlist_and_exact_plan_sport_gender(self):
        self.client.force_authenticate(self.athlete)
        data=self.client.get(f"/api/gym/{self.gym.pk}/").json()
        self.assertTrue(data["explicit_unit_mode"])
        self.assertEqual({(u["sport_id"], u["gender"]) for u in data["sport_units"]},
                         {(self.fit.pk,"male"),(self.fit.pk,"female"),(self.pool.pk,"female")})
        self.assertEqual(len(data["sports"]),2)
        self.assertEqual(data["prices"],[])
        raw=str(data)
        for private in ("visit_price","quiet_price_1","manager_name","manager_phone","111111","222222","333333","Private phone"):
            self.assertNotIn(private,raw)
        data=self.client.get(f"/api/gym/{self.gym.pk}/sports-access/").json()
        permissions={(u["sport_id"],u["gender"]):u["has_access"] for u in data["sport_units"]}
        self.assertEqual(permissions,{(self.fit.pk,"female"):True,(self.fit.pk,"male"):False,(self.pool.pk,"female"):False})
        self.assertEqual({s["id"]:s["has_access"] for s in data["sports"]},{self.fit.pk:True,self.pool.pk:False})

    def test_public_unit_schedule_and_nearby_entitlement(self):
        self.women.work_days="6"
        self.women.day_overrides=[{"weekday":0,"is_closed":False,"open_time":"12:00","close_time":"14:00"}]
        self.women.save()
        url=f"/api/gym/{self.gym.pk}/sport/{self.fit.pk}/schedule/?gender=female"
        data=self.client.get(url).json()
        self.assertEqual(data["gender_restriction"], "female")
        self.assertEqual({row["day_of_week"] for row in data["schedules"]},{0,1})
        self.assertTrue(all(row["unit_id"]==self.women.pk for row in data["schedules"]))
        self.client.force_authenticate(self.athlete)
        near="/api/gym/nearby/?lat=35.1&lon=51.2&radius=10"
        result = next(g for g in self.client.get(near).json() if g["id"]==self.gym.pk)
        self.assertTrue(result["has_access"])
        self.women.is_active=False;self.women.save(update_fields=["is_active"])
        result = next(g for g in self.client.get(near).json() if g["id"]==self.gym.pk)
        self.assertFalse(result["has_access"])

    def test_manager_can_only_read_and_change_assigned_unit(self):
        self.client.force_authenticate(self.manager)
        result=self.client.get(self.base+"sport-units/").json()
        self.assertTrue(result["can_manage"])
        self.assertEqual([u["id"] for u in result["results"]],[self.women.pk])
        r=self.client.patch(self.base+f"sport-units/{self.men.pk}/",{"manager_name":"Tamper"},format="json")
        self.assertEqual(r.status_code,404)
        r=self.client.patch(self.base+f"sport-units/{self.women.pk}/",{"visit_price":1},format="json")
        self.assertEqual(r.status_code,400)
        r=self.client.patch(self.base+f"sport-units/{self.women.pk}/",{"manager_name":"Test manager"},format="json")
        self.assertEqual(r.status_code,200,r.data)
        self.women.refresh_from_db();self.assertEqual(self.women.manager_name,"Test manager")
        self.assertEqual(self.women.visit_price,222222)
        self.assertEqual(self.client.get(f"/api/gym-panel/gyms/{self.other.pk}/sport-units/").status_code,403)
        self.client.force_authenticate(self.owner)
        self.assertEqual(len(self.client.get(self.base+"sport-units/").json()["results"]),4)

    def test_unit_permission_denied_without_grants(self):
        self.manager_access.use_role_defaults=False
        self.manager_access.save(update_fields=["use_role_defaults"])
        self.client.force_authenticate(self.manager)
        self.assertEqual(self.client.get(self.base+"sport-units/").status_code,403)
        self.assertEqual(self.client.patch(self.base+f"sport-units/{self.women.pk}/",{"manager_name":"Tamper"},format="json").status_code,403)

    def test_scope_by_exact_pair_including_unknown(self):
        for sport, gender in [(self.fit,"male"),(self.fit,"female"),(self.pool,"female"),(self.fit,"unknown")]:
            GymVisit.objects.create(gym=self.gym,sport=sport,source="token",settlement_gender=gender,price=123)
        scope=unit_visit_filter(self.manager,self.gym.pk)
        qs=GymVisit.objects.filter(gym=self.gym).filter(scope)
        self.assertEqual(list(qs.values_list("settlement_gender",flat=True)),["female"])
        self.assertIsNone(unit_visit_filter(self.owner,self.gym.pk))
        self.manager_access.sport_units.clear()
        self.assertFalse(scoped_units(self.manager,self.gym.pk).exists())
        self.assertFalse(GymVisit.objects.filter(gym=self.gym).filter(unit_visit_filter(self.manager,self.gym.pk)).exists())

    def test_staged_activation_requires_confirmation_and_assignments(self):
        self.gym.sport_units_enabled=False; self.gym.save(update_fields=["sport_units_enabled"])
        self.assertEqual(admission_terms(self.gym,self.fit.pk,"male").price,77777)
        data = self.client.get(f"/api/gym/{self.gym.pk}/").json()
        self.assertFalse(data["explicit_unit_mode"]); self.assertEqual(data["sport_units"],[])
        admin=User.objects.create_superuser(phone_number="09100007405",password="TestPass123!",gender="male")
        self.client.force_login(admin)
        path=f"/panel/gyms/{self.gym.pk}/units/activate/"
        self.client.post(path,{})
        self.gym.refresh_from_db();self.assertFalse(self.gym.sport_units_enabled)
        self.manager_access.sport_units.clear()
        self.client.post(path,{"confirm":"activate"})
        self.gym.refresh_from_db();self.assertFalse(self.gym.sport_units_enabled)
        self.manager_access.sport_units.add(self.women)
        self.client.post(path,{"confirm":"activate"})
        self.gym.refresh_from_db();self.assertTrue(self.gym.sport_units_enabled)
        self.gym.sport_units.update(is_active=False)
        self.assertFalse(admission_terms(self.gym,self.fit.pk,"male").allowed)

    def test_platform_admin_form_creates_unit_and_stable_pair(self):
        admin=User.objects.create_superuser(phone_number="09100007404",password="TestPass123!",gender="male")
        self.client.force_login(admin)
        path=f"/panel/gyms/{self.gym.pk}/units/new/"
        r=self.client.get(path)
        self.assertEqual(r.status_code,200)
        r=self.client.post(path,{"sport":self.pool.pk,"gender":"male","is_active":"on","work_days":["0","1"],"open_time":"09:00","close_time":"18:00",
                                 "visit_price":"5000","day_overrides":"[]","quiet_day_windows":"[]"})
        self.assertEqual(r.status_code,302, str(r.context and r.context["form"].errors))
        unit=GymSportUnit.objects.get(gym=self.gym,sport=self.pool,gender="male")
        self.assertEqual(unit.visit_price,5000)
        edit=f"/panel/gyms/{self.gym.pk}/units/{unit.pk}/"
        r=self.client.post(edit,{"sport":self.fit.pk,"gender":"female","is_active":"on","work_days":["0"],"open_time":"09:00","close_time":"18:00","visit_price":"6000",
                                 "day_overrides":"[]","quiet_day_windows":"[]"})
        self.assertEqual(r.status_code,302, str(r.context and r.context["form"].errors))
        unit.refresh_from_db()
        self.assertEqual((unit.sport_id,unit.gender,unit.visit_price),(self.pool.pk,"male",6000))
