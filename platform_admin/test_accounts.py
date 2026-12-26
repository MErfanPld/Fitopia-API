from django.test import TestCase
from django.urls import reverse

from gym.models import Gym, GymPayout
from .payout_test_fixtures import receipt,set_bank
from users.models import User


class AccountTests(TestCase):
    def setUp(self):
        self.gym = Gym.objects.create(name="الف", address="a", phone="1", latitude=1, longitude=1)
        self.url = reverse("platform_admin:gym_account", args=[self.gym.pk])
        self.client.force_login(User.objects.create_superuser(phone_number="09120000123"))

    def test_details(self):
        data = dict(action="bank", card="۶۰۳۷-۹۹۷۵-۱۲۳۴-۵۶۷۰", iban="IR062960000000100324200001",
                    next_payment="2027-01-01T10:00")
        self.assertRedirects(self.client.post(self.url, data), self.url)
        self.assertNotIn(b"60379975", bytes(self.gym.bank_account.encrypted_details))
        response = self.client.get(self.url)
        self.assertContains(response, "6037997512345670")
        self.assertContains(response, data["iban"])
        self.assertContains(response, "۱۴۰۵/۱۰/۱۱ ۱۰:۰۰")
        response = self.client.post(self.url, {**data, "iban": "IR123", "card": "123"})
        self.assertEqual(set(response.context["bank"].errors), {"card", "iban"})
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), reverse("platform_admin:login"), fetch_redirect_response=False)

    def test_ledger(self):
        self.gym.visits.create(source="token", price=100000)
        self.gym.visits.create(source="manual", price=700)
        data = dict(action="payment", amount=40000, paid_at="2025-02-01T12:15", reference="۱۲۳")
        self.assertRedirects(self.client.post(self.url, data), self.url)
        self.assertFalse(self.gym.payouts.exists())
        from django.utils import timezone
        from datetime import datetime
        GymPayout.objects.create(gym=self.gym,amount=40000,paid_at=timezone.make_aware(datetime(2025,2,1,12,15)),reference="123")
        response=self.client.get(self.url)
        self.assertEqual(response.context["balance"],60000)
        self.assertContains(self.client.get(self.url + "?tab=visits"), "100,000")
        self.client.post(self.url, {**data, "amount": -50, "reference": "456"})
        self.client.post(reverse("platform_admin:gym_delete", args=[self.gym.pk]))
        self.assertEqual(self.gym.payouts.count(), 1)

    def test_jalali_payment_and_report(self):
        from datetime import date
        from django.utils import timezone
        from .jalali import jalali

        from datetime import datetime
        from .gym_accounts import PaymentForm
        data=dict(amount=100,reference="abc",paid_at="۱۴۰۳/۱۲/۳۰ ۲۳:۴۵")
        form=PaymentForm(data,{"receipt":receipt()})
        self.assertTrue(form.is_valid(),form.errors)
        paid=form.cleaned_data["paid_at"]
        self.assertEqual(timezone.localtime(paid).strftime("%Y-%m-%d %H:%M"), "2025-03-20 23:45")
        self.assertEqual(jalali(paid, "%Y/%m/%d %H:%M"), data["paid_at"])
        invalid=PaymentForm({**data,"paid_at":"1402/12/30 11:15"},{"receipt":receipt()})
        self.assertIn("paid_at",invalid.errors)
        report = self.client.get(reverse("platform_admin:reports"), {"from": "۱۴۰۳/۱۲/۳۰", "to": "1404/01/01"})
        self.assertEqual(report.context["d_from"], date(2025, 3, 20))
        self.assertEqual(report.context["d_to"], date(2025, 3, 21))
        self.assertContains(report, "۱۴۰۴/۰۱/۰۱")

    def test_weekly_settlement_and_price_windows(self):
        from datetime import datetime
        from django.utils import timezone
        from gym.models import GymPeakWindow, GymWeeklySettlement
        from gym_panel.models import GymVisit
        self.gym.gender = "both"
        self.gym.men_visit_price = 100000
        self.gym.women_visit_price = 110000
        self.gym.men_off_peak_price = 70000
        self.gym.men_off_peak_price_2 = 60000
        self.gym.women_off_peak_price = 80000
        self.gym.women_off_peak_price_2 = 65000
        self.gym.save()
        GymPeakWindow.objects.create(gym=self.gym, gender="male", slot=1, start_time="08:00", end_time="10:00")
        GymPeakWindow.objects.create(gym=self.gym, gender="female", slot=2, start_time="16:00", end_time="18:00")
        when = lambda hour: timezone.make_aware(datetime(2025, 2, 5, hour), timezone.get_current_timezone())
        self.assertEqual(self.gym.settlement_price(when(9), "male"), 70000)
        self.assertEqual(self.gym.settlement_price(when(17), "female"), 65000)
        self.assertEqual(self.gym.settlement_price(when(17), "male"), 100000)
        self.assertEqual(self.gym.settlement_price(when(9), "female"), 110000)
        self.assertEqual(self.gym.settlement_price(when(12), "female"), 110000)
        for hour, price, category in ((9, 70000, 1), (12, 110000, 0), (17, 65000, 2)):
            visit = GymVisit.objects.create(gym=self.gym, price=price, pricing_window=category, source="token")
            GymVisit.objects.filter(pk=visit.pk).update(created_at=when(hour))
        response = self.client.get(self.url)
        self.assertEqual(response.context["ordinary"]["amount"], 110000)
        self.assertEqual(response.context["quiet_1"]["amount"], 70000)
        self.assertEqual(response.context["quiet_2"]["amount"], 65000)
        self.assertEqual(response.context["weeks"][0]["total"], 245000)
        set_bank(self.gym)
        payment = {"receipt":receipt(), "action": "confirm_week", "period_start": "2025-02-05", "amount": 245000,
                   "reference": "BANK-001", "paid_at": "2025-02-12T10:00"}
        self.assertRedirects(self.client.post(self.url, payment), self.url)
        self.assertEqual(GymWeeklySettlement.objects.get(gym=self.gym).amount, 245000)
        self.client.post(self.url, dict(payment,receipt=receipt()))
        self.assertEqual(self.gym.payouts.count(), 1)
