from datetime import timedelta
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from gym.models import Gym, Sport, SportCategory
from gym_panel.models import GymStaffAccess, GymVisit
from subscriptions.models import Plan, UserSubscription
from tokens.models import GymToken
from users.models import User

class ClubAdmissionPrivacyTests(TestCase):
    def setUp(self):
        self.gym = Gym.objects.create(name='QA club', address='QA only', phone='02100000000', latitude=35.1, longitude=51.1)
        self.owner = User.objects.create_user(phone_number='09100000001', password='Local-QA-only-123', gender='male', is_staff_user=True, username='owner_qa')
        self.member = User.objects.create_user(phone_number='09100000002', password='Local-QA-only-123', gender='male', full_name='QA member')
        self.sport = Sport.objects.create(name='QA sport', category=SportCategory.objects.create(title='QA', slug='qa-club'))
        self.gym.sports.add(self.sport)
        GymStaffAccess.objects.create(user=self.owner, gym=self.gym, role='owner')
        plan = Plan.objects.create(name='QA', price=1000, duration_days=30, token_count=4)
        plan.gyms.add(self.gym); plan.sport_access.create(gym=self.gym, sport=self.sport)
        self.sub = UserSubscription.objects.create(user=self.member, plan=plan, tokens_total=4, paid_amount=1000, end_date=timezone.now()+timedelta(days=30))
        self.base = f'/api/gym-panel/gyms/{self.gym.pk}/tokens/'
        self.client = APIClient(); self.client.force_authenticate(self.owner)

    def test_visit_and_lookup_data_minimized(self):
        tok=GymToken.objects.create(subscription=self.sub,gym=self.gym)
        payload={'sport_id': self.sport.pk,'token_code': tok.token_code}
        lookup = self.client.post(self.base+'lookup/',payload,format='json')
        self.assertEqual(lookup.status_code,200)
        self.assertEqual(set(lookup.data['user']),{'full_name','phone_number'})
        admit=self.client.post(self.base+'admit/',payload,format='json')
        self.assertEqual(admit.status_code,200,admit.data)
        self.assertEqual(set(admit.data['user']),{'full_name','phone_number'})
        today=self.client.get(self.base+'today/')
        self.assertEqual(today.status_code,200)
        self.assertEqual(today.data['count'],1)
        self.assertEqual(set(today.data['results'][0]),{'id','full_name','phone','visited_at'})
        self.assertEqual(today.data['results'][0]['full_name'],'QA member')
        self.assertEqual(today.data['results'][0]['phone'], self.member.phone_number)
        self.assertEqual(GymVisit.objects.filter(token=tok).count(),1)

    def test_expired_universal_token_does_not_disclose_identity(self):
        tok=GymToken.objects.create(subscription=self.sub,status='expired',valid_until=timezone.now()-timedelta(minutes=1))
        response=self.client.post(self.base+'lookup/',{'sport_id':self.sport.pk,'token_code':tok.token_code},format='json')
        self.assertEqual(response.status_code,400)
        self.assertIsNone(response.data['user'])
        self.assertIsNone(response.data['valid_until'])
        self.assertIsNone(response.data['used_at'])
