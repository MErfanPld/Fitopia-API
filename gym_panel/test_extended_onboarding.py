from datetime import time
from django.test import TestCase
from django.utils import timezone
from django.core.cache import cache
from rest_framework.test import APIClient
from gym.models import Gym, GymSportUnit, Sport, SportCategory
from gym.sport_units import admission_terms, scoped_units, access_is_unit_scoped
from gym_panel.models import GymOwnerTerms, GymStaffAccess, GymChangeRequest
from users.models import User

PWD="OriginalStrongPwd!78"
NEW="UpdatedStrongPwd!93"

class ExtendedOnboardingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner=User.objects.create_user(phone_number='09135550001',username='owner_setup',password=PWD,gender='male',is_staff_user=True)
        self.manager=User.objects.create_user(phone_number='09135550002',username='manager_setup',password=PWD,gender='female',is_staff_user=True)
        self.admin=User.objects.create_superuser(phone_number='09135550003',username='admin_setup',password=PWD,gender='male')
        self.gym=Gym.objects.create(name='آزمایشگاه باشگاه',address='نشانی اصلی',phone='02112345678',description='متن موجود',latitude=35.1,longitude=51.1,gender='both',agreed_visit_price=77777,work_days='0,1,2,3,4,5,6',open_time=time(0),close_time=time(23,59))
        self.other=Gym.objects.create(name='باشگاه دوم',address='دیگر',phone='02112345679',latitude=35.2,longitude=51.2,gender='women')
        category=SportCategory.objects.create(title='آزمایش',slug='setup-test')
        self.sport=Sport.objects.create(name='بدنسازی',category=category)
        self.other_sport=Sport.objects.create(name='شنا',category=category)
        self.gym.sports.add(self.sport);self.other.sports.add(self.other_sport)
        self.access=GymStaffAccess.objects.create(user=self.owner,gym=self.gym,role='owner')
        self.second=GymStaffAccess.objects.create(user=self.owner,gym=self.other,role='owner')
        self.terms=GymOwnerTerms.objects.create(body='متن قوانین معتبر',version=1)
        self.c=APIClient()
        self.base=f'/api/gym-panel/gyms/{self.gym.pk}/onboarding/'
        r=self.c.post('/api/gym-panel/auth/login/',{'username':self.owner.username,'password':PWD},format='json')
        self.assertEqual(r.status_code,200,r.data)
        self.old=r.data['tokens'];self.c.credentials(HTTP_AUTHORIZATION='Bearer '+self.old['access'])
    def step(self, action, **data):
        return self.c.post(self.base,{'action':action,**data},format='json')
    def assertStage(self,name):
        response=self.c.get(self.base)
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(response.data['stage'],name,response.data)
        self.assertEqual(response['Cache-Control'],'no-store')
    def first_two(self):
        self.assertEqual(self.step('terms',accepted=True,version=1).status_code,200)
        r=self.step('password',new_password=NEW)
        self.assertEqual(r.status_code,200,r.data)
        self.fresh=r.data['tokens'];self.c.credentials(HTTP_AUTHORIZATION='Bearer '+self.fresh['access'])
    def profile(self):
        self.first_two()
        r=self.step('profile',profile={'phone':'02111111111','description':'متن جدید'},correction={'name':'نام پیشنهادی'})
        self.assertEqual(r.status_code,200,r.data)
    def unit(self, gender, **data):
        return {'sport_id':self.sport.pk,'gender':gender,'work_days':'0,1,2,3,4,5,6','open_time':'08:00','close_time':'21:00','session_price':123456,**data}
    def units(self):
        self.profile()
        r=self.step('units',units=[self.unit('female'),self.unit('male')])
        self.assertEqual(r.status_code,200,r.data)
    def test_owner_full_flow_reauth_resume_skip_and_global_password(self):
        self.assertStage('terms')
        self.assertEqual(self.step('profile',profile={}).status_code,409)
        self.assertEqual(self.step('terms',accepted=True,version=99).status_code,400)
        self.assertEqual(self.step('terms',accepted=True,version=1).data['stage'],'password')
        self.assertEqual(self.step('password',new_password=PWD).status_code,400)
        r=self.step('password',new_password=NEW)
        self.assertEqual(r.status_code,200,r.data)
        self.assertEqual(r.data['stage'],'profile')
        stale=APIClient();stale.credentials(HTTP_AUTHORIZATION='Bearer '+self.old['access'])
        self.assertEqual(stale.get(self.base).status_code,401)
        self.assertEqual(stale.post('/api/accounts/token/refresh/',{'refresh':self.old['refresh']},format='json').status_code,401)
        self.c.credentials(HTTP_AUTHORIZATION='Bearer '+r.data['tokens']['access'])
        self.assertStage('profile')
        self.assertEqual(self.c.get(f'/api/gym-panel/gyms/{self.other.pk}/onboarding/').data['stage'],'profile')
        self.assertEqual(self.step('profile',profile={'phone':'02123456789','description':'متن تازه','name':'تغییر غیرمجاز'}).status_code,400)
        self.assertEqual(self.step('profile',profile={'phone':'02123456789','description':'متن تازه'},correction={'name':'پیشنهاد اصلاح'}).data['stage'],'units')
        self.gym.refresh_from_db();self.assertEqual(self.gym.name,'آزمایشگاه باشگاه')
        self.assertEqual(GymChangeRequest.objects.get().payload,{'name':'پیشنهاد اصلاح'})
        self.assertStage('units')
        self.assertEqual(self.step('units',units=[self.unit('male')]).status_code,400)
        self.assertFalse(self.gym.sport_units.exists())
        self.assertEqual(self.step('units',units=[self.unit('male'),self.unit('female',visit_price=900)]).status_code,400)
        self.assertEqual(self.step('units',units=[self.unit('male'),self.unit('female',sport_id=self.other_sport.pk)]).status_code,400)
        self.assertEqual(self.step('units',units=[self.unit('male'),self.unit('female',open_time='21:00')]).status_code,400)
        self.assertEqual(self.step('units',units=[self.unit('male'),self.unit('female')]).data['stage'],'employees')
        self.assertEqual(self.gym.sport_units.count(),2)
        self.assertTrue(all(u.owner_setup_pending and not u.is_active and u.visit_price is None for u in self.gym.sport_units.all()))
        self.assertEqual(self.step('employees',skip=False).status_code,400)
        self.assertEqual(self.step('employees',skip=True).data['stage'],'complete')
        self.assertStage('complete')
        self.assertFalse(Gym.objects.get(pk=self.gym.pk).sport_units_enabled)
        self.assertEqual(self.step('units',units=[]).status_code,409)
    def test_pending_staff_no_scope_until_real_admin_activation(self):
        self.units()
        female=self.gym.sport_units.get(gender='female')
        grant=GymStaffAccess.objects.create(user=self.manager,gym=self.gym,role='manager',onboarding_unit_scope=True)
        grant.sport_units.add(female)
        self.assertTrue(access_is_unit_scoped(grant))
        self.assertEqual(scoped_units(self.manager,self.gym.pk).count(),0)
        self.assertEqual(self.step('employees',skip=True).status_code,400)
        self.assertEqual(self.step('employees',skip=False).data['stage'],'complete')
        c=APIClient();c.force_authenticate(self.manager)
        self.assertEqual(c.get(self.base).status_code,403)
        self.assertEqual(c.get(f'/api/gym-panel/gyms/{self.gym.pk}/members/').status_code,403)
        self.assertTrue(c.post(f'/api/gym-panel/gyms/{self.gym.pk}/tokens/lookup/',{'sport_id':self.sport.pk,'token_code':'12345'},format='json').status_code>=400)
        self.assertTrue(c.get('/api/gym-panel/gyms/').data[0]['unit_scoped'])
        self.assertEqual(admission_terms(self.gym,self.sport.pk,'male').price,77777)
        self.gym.sport_units.update(is_active=True,visit_price=123)
        self.assertEqual(scoped_units(self.manager,self.gym.pk).count(),0)
        c.force_login(self.admin)
        r=c.post(f'/panel/gyms/{self.gym.pk}/units/activate/',{'confirm':'activate'})
        self.assertEqual(r.status_code,302)
        self.gym.refresh_from_db()
        self.assertTrue(self.gym.sport_units_enabled)
        self.assertFalse(self.gym.sport_units.filter(owner_setup_pending=True).exists())
        self.assertEqual(list(scoped_units(self.manager,self.gym.pk).values_list('pk',flat=True)),[female.pk])
    def test_existing_owner_and_legacy_staff_preserved(self):
        now=timezone.now()
        self.access.accepted_terms_version=1;self.access.onboarding_password_set_at=now;self.access.profile_completed_at=now
        self.access.units_completed_at=now;self.access.employees_completed_at=now;self.access.save()
        staff=GymStaffAccess.objects.create(user=self.manager,gym=self.gym,role='manager')
        self.assertStage('complete')
        self.assertIsNone(scoped_units(self.manager,self.gym.pk))
        self.assertFalse(staff.onboarding_unit_scope)
        self.assertEqual(self.step('profile',profile={'description':'changed'}).status_code,409)
        self.assertEqual(Gym.objects.get(pk=self.gym.pk).description,'متن موجود')
