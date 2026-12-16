from django.test import TestCase
from django.urls import reverse

from gym.models import Gym
from users.models import User


class AccountTests(TestCase):
    def setUp(self):
        self.gym = Gym.objects.create(name="الف", address="a", phone="1", latitude=1, longitude=1)
        self.url = reverse("platform_admin:gym_account", args=[self.gym.pk])
        self.client.force_login(User.objects.create_superuser(phone_number="09120000123"))

    def test_details(self):
        data = dict(action="bank", card="۶۰۳۷-۹۹۷۵-۱۲۳۴-۵۶۷۸", iban="IR062960000000100324200001",
                    next_payment="2027-01-01T10:00")
        self.assertRedirects(self.client.post(self.url, data), self.url)
        self.assertNotIn(b"60379975", bytes(self.gym.bank_account.encrypted_details))
        response = self.client.get(self.url)
        self.assertContains(response, "6037997512345678")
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
        response = self.client.post(self.url, {**data, "reference": "123"})
        self.assertContains(response, "قبلاً")
        self.assertEqual(response.context["balance"], 60000)
        self.assertContains(self.client.get(self.url + "?tab=visits"), "100,000")
        self.client.post(self.url, {**data, "amount": -50, "reference": "456"})
        self.client.post(reverse("platform_admin:gym_delete", args=[self.gym.pk]))
        self.assertEqual(self.gym.payouts.count(), 1)

    def test_jalali_payment_and_report(self):
        from datetime import date
        from django.utils import timezone
        from .jalali import jalali

        data = dict(action="payment", amount=100, reference="abc", paid_at="۱۴۰۳/۱۲/۳۰ ۲۳:۴۵")
        self.assertRedirects(self.client.post(self.url, data), self.url)
        paid = self.gym.payouts.get().paid_at
        self.assertEqual(timezone.localtime(paid).strftime("%Y-%m-%d %H:%M"), "2025-03-20 23:45")
        self.assertEqual(jalali(paid, "%Y/%m/%d %H:%M"), data["paid_at"])
        invalid = self.client.post(self.url, {**data, "paid_at": "1402/12/30 11:15"})
        self.assertIn("paid_at", invalid.context["payment"].errors)
        report = self.client.get(reverse("platform_admin:reports"), {"from": "۱۴۰۳/۱۲/۳۰", "to": "1404/01/01"})
        self.assertEqual(report.context["d_from"], date(2025, 3, 20))
        self.assertEqual(report.context["d_to"], date(2025, 3, 21))
        self.assertContains(report, "۱۴۰۴/۰۱/۰۱")
