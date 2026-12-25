from datetime import timedelta
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from gym.models import Gym, GymSportUnit, Sport, SportCategory
from gym_panel.models import GymStaffAccess, GymVisit
from subscriptions.models import Plan, UserSubscription
from tokens.models import GymToken
from users.models import User


class FinancialAdmissionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(phone_number="09300000111", gender="female", password="Test123456")
        self.gym = Gym.objects.create(name="مجتمع", address="a", phone="1", latitude=1, longitude=1,
                                      women_visit_price=90, men_visit_price=100, gender="both")
        self.sport = Sport.objects.create(name="ورزش", category=SportCategory.objects.create(title="عمومی",slug="all"))
        self.gym.sports.add(self.sport)
        self.plan = Plan.objects.create(name="P", duration_days=7,token_count=5,price=0)
        self.plan.gyms.add(self.gym)
        self.plan.sport_access.create(gym=self.gym,sport=self.sport)
        self.sub = UserSubscription.objects.create(user=self.user, plan=self.plan, paid_amount=0)

    def test_gender_price_snapshot_and_preissued_cooldown(self):
        one=GymToken.objects.create(subscription=self.sub,gym=self.gym)
        two=GymToken.objects.create(subscription=self.sub,gym=self.gym)
        self.assertTrue(one.use(sport_id=self.sport.pk))
        self.assertFalse(two.use(sport_id=self.sport.pk))
        self.assertEqual(GymVisit.objects.get(token=one).settlement_gender,"female")
        self.assertEqual(GymVisit.objects.get(token=one).price,90)
        # Later corrected athlete profile and club tariff never rewrite the first entry.
        self.user.gender="male";self.user.save(update_fields=["gender"])
        self.gym.women_visit_price=200;self.gym.save(update_fields=["women_visit_price"])
        self.assertEqual(GymVisit.objects.get(token=one).settlement_gender,"female")
        self.assertEqual(GymVisit.objects.get(token=one).price,90)
        GymToken.objects.filter(pk=one.pk).update(used_at=timezone.now()-timedelta(hours=4,seconds=1))
        self.assertTrue(two.use(sport_id=self.sport.pk))
        self.assertEqual(GymVisit.objects.get(token=two).price,100)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.tokens_used,2)

    def test_gender_active_and_player_inactive_cannot_charge(self):
        token=GymToken.objects.create(subscription=self.sub,gym=self.gym)
        self.gym.gender="men";self.gym.save(update_fields=["gender"])
        self.assertFalse(token.use(sport_id=self.sport.pk))
        self.gym.gender="both";self.gym.is_open=False
        self.gym.save(update_fields=["gender","is_open"])
        self.assertFalse(token.use(sport_id=self.sport.pk))
        self.gym.is_open=True;self.gym.save(update_fields=["is_open"])
        self.gym.women_work_days="";self.gym.save(update_fields=["women_work_days"])
        self.assertFalse(token.use(sport_id=self.sport.pk))
        self.gym.women_work_days=None;self.gym.save(update_fields=["women_work_days"])
        self.user.is_active=False;self.user.save(update_fields=["is_active"])
        self.assertFalse(token.use(sport_id=self.sport.pk))
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.tokens_used,0)
        self.assertFalse(GymVisit.objects.filter(token=token).exists())
