"""Real HTTP-role journey for synthetic Fitopia complex, no real SMS or payment."""
from datetime import time, timedelta
from django.core.cache import cache
from django.test import TestCase, Client, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from gym.models import Gym, GymSportUnit, GymPayout, GymWeeklySettlement, Sport, SportCategory
from gym.settlements import week_start
from gym_panel.models import GymStaffAccess, GymVisit
from subscriptions.models import Plan, PaymentTransaction, UserSubscription
from users.models import User

from platform_admin.payout_test_fixtures import receipt,set_bank
PWD = 'Qa-only-Complex-726!'

@override_settings(PAYMENT_MODE='test', PAYMENT_PROVIDER='', OTP_DEV_FIXED_CODE='11111', SMS_BACKEND='accounts.sms.console_backend', REALTIME_ENABLED=False)
class WholeComplexAcceptance(TestCase):
    def setUp(self):
        cache.clear()
        self.gym = Gym.objects.create(name='مجموعه آزمایشی فیتوپیا', address='آدرس مجازی', phone='02100000000', latitude=35.1, longitude=51.1, gender='both', sport_units_enabled=True)
        self.other = Gym.objects.create(name='Other QA', address='QA only', phone='02100000001', latitude=35.2, longitude=51.2)
        category = SportCategory.objects.create(title='QA strength', slug='qa-complex-strength')
        self.sport = Sport.objects.create(name='بدنسازی آزمایشی', category=category)
        self.crossfit = Sport.objects.create(name='کراس‌فیت آزمایشی', category=category)
        self.gym.sports.add(self.sport, self.crossfit)
        unit_settings = dict(gym=self.gym, work_days='0,1,2,3,4,5,6', open_time=time(0), close_time=time(23,59,59))
        self.women = GymSportUnit.objects.create(**unit_settings, sport=self.sport, gender='female', visit_price=110000, session_price=200000)
        self.men = GymSportUnit.objects.create(**unit_settings, sport=self.sport, gender='male', visit_price=90000, session_price=190000)
        self.cross = GymSportUnit.objects.create(**unit_settings, sport=self.crossfit, gender='male', visit_price=150000)
        self.plan = Plan.objects.create(name='QA membership', price=420000, duration_days=30, token_count=4)
        self.plan.gyms.add(self.gym)
        for sport in [self.sport, self.crossfit]:
            self.plan.sport_access.create(gym=self.gym,sport=sport)
        self.owner = User.objects.create_user(phone_number='09100000101', username='qa_owner_accept', password=PWD, full_name='مالک آزمایشی', gender='male',is_staff_user=True)
        GymStaffAccess.objects.create(user=self.owner, gym=self.gym,role='owner')
        self.admin = User.objects.create_superuser(phone_number='09100000109', username='qa_admin_accept', password=PWD,gender='male')
        self.base = f'/api/gym-panel/gyms/{self.gym.pk}/'

    def _login_staff(self, username):
        c=APIClient(); r=c.post('/api/gym-panel/auth/login/',{'username':username,'password':PWD},format='json')
        self.assertEqual(r.status_code,200,r.data); c.credentials(HTTP_AUTHORIZATION='Bearer '+r.data['tokens']['access']); return c,r.data

    def _register_buy(self, phone, name, gender):
        c=APIClient(); r=c.post('/api/accounts/otp/send/',{'phone_number':phone,'purpose':'register'},format='json'); self.assertEqual(r.status_code,200,r.data)
        r=c.post('/api/accounts/register/',{'phone_number':phone,'full_name':name,'otp_code':'11111','birth_date':'1999-01-01','gender':gender,'password':PWD},format='json')
        self.assertEqual(r.status_code,201,r.data)
        c.credentials(HTTP_AUTHORIZATION='Bearer '+r.data['tokens']['access'])
        r=c.post('/api/subscriptions/purchase/',{'plan_id':self.plan.pk},format='json'); self.assertEqual(r.status_code,202,r.data)
        self.assertTrue(r.data['is_test']); pid=r.data['payment_id']
        self.assertEqual(c.post(f'/api/subscriptions/payments/{pid}/test-complete/',{'action':'approve'},format='json').status_code,200)
        self.assertEqual(c.post(f'/api/subscriptions/payments/{pid}/test-complete/',{'action':'approve'},format='json').status_code,200)
        user=User.objects.get(phone_number=phone)
        self.assertEqual(UserSubscription.objects.filter(user=user).count(),1)
        self.assertTrue(PaymentTransaction.objects.get(pk=pid).is_test)
        r=c.post('/api/tokens/request/',{'gym_id':self.gym.pk},format='json'); self.assertEqual(r.status_code,201,r.data)
        return c, user, r.data['token_code']

    def test_owner_staff_user_admin_complex_journey(self):
        owner, owner_login=self._login_staff(self.owner.username)
        self.assertEqual(owner_login['gyms'][0]['role'],'owner')
        r=owner.post(self.base+'employees/',{'username':'qa_women_manager','phone_number':'09100000102','full_name':'مدیر بانوان آزمایشی','gender':'female','password':PWD,'role':'manager','sport_unit_ids':[self.women.pk]},format='json')
        self.assertEqual(r.status_code,201,r.data); staff_pk=r.data['id']
        r=owner.put(self.base+f'employees/{staff_pk}/permissions/',{'codes':['attendance.view','attendance.create','finance.view'],'use_role_defaults':False},format='json')
        self.assertEqual(r.status_code,200,r.data)
        manager,login=self._login_staff('qa_women_manager')
        self.assertTrue(login['gyms'][0]['unit_scoped']); self.assertEqual(login['gyms'][0]['sport_unit_ids'],[self.women.pk])
        c_w, athlete_w, code_w=self._register_buy('09100000103','ورزشکار بانوان آزمایشی','female')
        c_m, athlete_m, code_m=self._register_buy('09100000104','ورزشکار آقایان آزمایشی','male')
        detail=APIClient().get(f'/api/gym/{self.gym.pk}/'); self.assertEqual(detail.status_code,200)
        self.assertEqual(len(detail.data['sport_units']),3)
        self.assertTrue(all('visit_price' not in unit and 'manager_phone' not in unit for unit in detail.data['sport_units']))
        sports=manager.get(self.base+'tokens/sports/'); self.assertEqual(sports.status_code,200); self.assertEqual({row['id'] for row in sports.data},{self.sport.pk})
        male={'sport_id':self.sport.pk,'token_code':code_m}; female={'sport_id':self.sport.pk,'token_code':code_w}
        for action in ('lookup','admit'):
            r=manager.post(self.base+f'tokens/{action}/',male,format='json'); self.assertEqual(r.status_code,403,r.data); self.assertNotIn(athlete_m.full_name,str(r.data))
        legacy=manager.post('/api/tokens/validate/',{**male,'gym_id':self.gym.pk},format='json'); self.assertEqual(legacy.status_code,403,legacy.data)
        check=manager.post(self.base+'tokens/lookup/',female,format='json'); self.assertEqual(check.status_code,200,check.data)
        self.assertTrue(check.data['can_admit']); self.assertEqual(set(check.data['user']),{'full_name','phone_number'})
        self.assertEqual(UserSubscription.objects.get(user=athlete_w).tokens_used,0)
        self.assertEqual(manager.post(self.base+'tokens/admit/',female,format='json').status_code,200)
        self.assertEqual(owner.post(self.base+'tokens/admit/',male,format='json').status_code,200)
        self.assertNotEqual(manager.post(self.base+'tokens/admit/',female,format='json').status_code,200)
        self.assertEqual(UserSubscription.objects.get(user=athlete_w).tokens_used,1)
        self.assertEqual(c_w.post('/api/tokens/request/',{'gym_id':self.gym.pk},format='json').status_code,400)
        self.assertEqual(GymVisit.objects.filter(gym=self.gym,source='token').count(),2)
        history=manager.get(self.base+'fitopia/visits/'); self.assertEqual(history.status_code,200,history.data)
        self.assertEqual(len(history.data['results']),1); self.assertEqual(history.data['results'][0]['full_name'],athlete_w.full_name)
        self.assertEqual(set(history.data['results'][0]),{'id','full_name','phone','visited_at'})
        today=manager.get(self.base+'tokens/today/'); self.assertEqual(today.status_code,200,today.data); self.assertEqual(today.data['count'],1)
        self.assertEqual(today.data['results'][0]['full_name'],athlete_w.full_name)
        used_other=manager.post(self.base+'tokens/lookup/',male,format='json'); self.assertIsNone(used_other.data.get('user'))
        finance=manager.get(self.base+'fitopia/settlements/'); self.assertEqual(finance.status_code,200,finance.data)
        self.assertEqual(finance.data['summary']['gender']['male']['amount'],0)
        self.assertEqual(finance.data['summary']['gender']['female']['amount'],110000)
        summary=owner.get(self.base+'fitopia/settlements/'); self.assertEqual(summary.status_code,200,summary.data)
        self.assertEqual(summary.data['summary']['gender']['male']['amount'],90000)
        self.assertEqual(summary.data['summary']['gender']['female']['amount'],110000)
        for route in ['members/','customers/','finance/transactions/','finance/payments/','audit-logs/','employees/']:
            self.assertEqual(manager.get(self.base+route).status_code,403,route)
        self.assertEqual(manager.get(f'/api/gym-panel/gyms/{self.other.pk}/fitopia/visits/').status_code,403)
        # Removing all permissions must not restore role defaults, even for an existing JWT.
        self.assertEqual(owner.put(self.base+f'employees/{staff_pk}/permissions/',{'codes':[],'use_role_defaults':False},format='json').status_code,200)
        self.assertEqual(manager.get(self.base+'tokens/today/').status_code,403)
        self.assertEqual(manager.get(self.base+'fitopia/settlements/').status_code,403)
        panel=Client(); r=panel.post('/panel/login/',{'username':self.admin.username,'password':PWD}); self.assertEqual(r.status_code,302)
        r=panel.get(f'/panel/gyms/{self.gym.pk}/account/'); self.assertEqual(r.status_code,200)
        self.assertEqual(panel.get('/panel/history/payments/').status_code,200)
        # An unfinished week cannot be marked paid, and a synthetic prior-week
        # ledger can be reconciled only once against an explicit fixture reference.
        this_week=week_start(timezone.localdate())
        paid_time=timezone.localtime(timezone.now()-timedelta(minutes=1)).strftime('%Y-%m-%dT%H:%M')
        account_url=f'/panel/gyms/{self.gym.pk}/account/'
        set_bank(self.gym)
        confirmation={'action':'confirm_week','period_start':str(this_week),'amount':'200000','reference':'QA-DO-NOT-TRANSFER-1','paid_at':paid_time}
        panel.post(account_url,dict(confirmation,receipt=receipt()))
        self.assertFalse(GymWeeklySettlement.objects.filter(gym=self.gym).exists())
        past=timezone.now()-timedelta(days=7)
        GymVisit.objects.filter(gym=self.gym,source='token').update(created_at=past,check_in_at=past)
        confirmation['period_start']=str(this_week-timedelta(days=7))
        response=panel.post(account_url,dict(confirmation,receipt=receipt())); self.assertEqual(response.status_code,302)
        settlement=GymWeeklySettlement.objects.get(gym=self.gym)
        self.assertEqual((settlement.amount,settlement.visit_count),(200000,2))
        self.assertEqual(settlement.gender_breakdown['female']['amount'],110000)
        self.assertEqual(settlement.gender_breakdown['male']['amount'],90000)
        panel.post(account_url,dict(confirmation,receipt=receipt()))
        self.assertEqual(GymWeeklySettlement.objects.filter(gym=self.gym).count(),1)
        self.assertEqual(GymPayout.objects.filter(gym=self.gym).count(),1)
        reconciled=owner.get(self.base+'fitopia/settlements/')
        self.assertEqual(reconciled.data['summary']['amount_settled'],200000)
        denied=Client(); denied.post('/panel/login/',{'username':self.owner.username,'password':PWD}); self.assertNotEqual(denied.get('/panel/history/payments/').status_code,200)
