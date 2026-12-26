from datetime import datetime, timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from gym.models import Gym, GymPayout, GymWeeklySettlement, GymSportUnit, Sport, SportCategory
from gym.settlements import week_start
from gym_panel.models import GymStaffAccess, GymVisit, StaffPermission, GymCustomer, FinanceTransaction
from subscriptions.models import Plan, PaymentTransaction

from .payout_test_fixtures import receipt,set_bank
User = get_user_model()


class SettlementIntegrityTests(TestCase):
    def setUp(self):
        self.gym = Gym.objects.create(name="مجتمع آزمایشی", address="a", phone="1", latitude=1, longitude=1)
        self.sport = Sport.objects.create(name="شنا", category=SportCategory.objects.create(title="عمومی", slug="all"))
        self.gym.sports.add(self.sport)
        self.owner = User.objects.create_user(phone_number="09300000011", gender="male", is_staff_user=True, password="Owner12345")
        GymStaffAccess.objects.create(user=self.owner, gym=self.gym, role="owner")
        self.staff = User.objects.create_user(phone_number="09300000012", gender="male", is_staff_user=True, password="Staff12345")
        self.accountant = User.objects.create_user(phone_number="09300000013", gender="male", is_staff_user=True, password="Staff12345")
        self.reception = User.objects.create_user(phone_number="09300000014", gender="female", is_staff_user=True, password="Staff12345")
        self.admin = User.objects.create_superuser(phone_number="09300000015", password="Admin12345")
        self.period = week_start(timezone.localdate()) - timedelta(days=14)
        self.when = timezone.make_aware(datetime.combine(self.period, datetime.min.time()).replace(hour=13))
        self.paid_at = timezone.make_aware(datetime.combine(self.period + timedelta(days=7), datetime.min.time()).replace(hour=15))
        self.admin_url = reverse("platform_admin:gym_account", args=[self.gym.pk])
        self.client.force_login(self.admin)
        set_bank(self.gym)
        self.api = APIClient()
        self.api.force_authenticate(self.owner)
        self.visit_url = f"/api/gym-panel/gyms/{self.gym.pk}/fitopia/visits/"
        self.settle_url = f"/api/gym-panel/gyms/{self.gym.pk}/fitopia/settlements/"

    def visit(self, gender, amount, window=0, gym=None):
        visit = GymVisit.objects.create(gym=gym or self.gym, sport=self.sport, price=amount,
                                       settlement_gender=gender, pricing_window=window,
                                       source="token", guest_name="مهمان", guest_phone="09120000000")
        GymVisit.objects.filter(pk=visit.pk).update(created_at=self.when)
        return visit

    def payment(self, **kw):
        return dict(receipt=receipt(),action="confirm_week", period_start=self.period.isoformat(), amount=180,
                    reference="BANK001", paid_at=self.paid_at.strftime("%Y-%m-%dT%H:%M"),
                    **kw)

    def test_scoped_gender_weekly_payment_and_legacy_unknown(self):
        self.visit("male", 100)
        self.visit("female", 70, 1)
        self.visit("unknown", 10, 3)
        response = self.api.get(self.visit_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.data["results"][0]), {"id","full_name","phone","visited_at"})
        summary = response.data["summary"]
        self.assertEqual(summary["gender"]["male"]["amount"], 100)
        self.assertEqual(summary["gender"]["female"]["amount"], 70)
        self.assertEqual(summary["gender"]["unknown"]["amount"], 10)
        self.assertEqual(summary["off_peak"]["amount"], 70)
        self.assertEqual(summary["unknown"]["amount"], 10)
        self.assertEqual(summary["earned_total"], 180)
        admin = self.client.get(self.admin_url)
        self.assertEqual(admin.status_code, 200)
        self.assertEqual(admin.context["finances"]["gender"], summary["gender"])
        self.assertContains(admin, "سوابق قدیمی")
        data = self.payment()
        self.assertRedirects(self.client.post(self.admin_url, data), self.admin_url)
        record = GymWeeklySettlement.objects.get(gym=self.gym)
        self.assertEqual(record.gender_breakdown["female"]["amount"], 70)
        self.assertEqual(record.sport_breakdown["male"][str(self.sport.pk)]["amount"],100)
        result = self.api.get(self.settle_url)
        self.assertEqual(result.status_code,200)
        week = result.data["weeks"][0]
        self.assertEqual(week["status"], "settled")
        self.assertEqual(week["payout"]["reference"], data["reference"])
        self.assertEqual(result.data["summary"]["paid_total"], 180)
        self.assertEqual(result.data["summary"]["balance"], 0)
        self.assertEqual(result.data["summary"]["amount_settled"], 180)
        # Repeated submission must not produce another payout.
        self.client.post(self.admin_url,dict(data,receipt=receipt()))
        self.assertEqual(self.gym.payouts.count(),1)
        # Changing a historical row is detected, not silently reallocated.
        GymVisit.objects.filter(gym=self.gym, settlement_gender="male").update(price=110)
        self.assertEqual(self.api.get(self.settle_url).data["weeks"][0]["status"],"unreconciled")

    def test_reconcile_existing_payment_and_disallow_unfinished_or_mismatched(self):
        self.visit("male",180)
        data = self.payment()
        for bad in (dict(data,period_start=week_start(timezone.localdate()).isoformat()),
                    dict(data,amount=179), dict(data,reference=""),
                    dict(data,paid_at=self.when.strftime("%Y-%m-%dT%H:%M"))):
            self.client.post(self.admin_url,dict(bad,receipt=receipt()))
        self.assertFalse(self.gym.weekly_settlements.exists())
        self.assertFalse(self.gym.payouts.exists())
        GymPayout.objects.create(gym=self.gym,amount=180,reference=data["reference"],paid_at=self.paid_at,recorded_by=self.admin)
        self.assertEqual(self.gym.payouts.count(),1)
        self.assertEqual(self.api.get(self.settle_url).data["summary"]["unallocated_paid"],180)
        self.client.post(self.admin_url,dict(data,reference="another-bank-payment",receipt=receipt()))
        self.assertFalse(self.gym.weekly_settlements.exists())
        self.client.post(self.admin_url,dict(data,receipt=receipt()))
        self.assertEqual(self.gym.payouts.count(),1)
        self.assertEqual(self.gym.weekly_settlements.count(),1)

    def test_unit_scoping_does_not_disclose_other_sport_gender_or_transfer(self):
        self.visit("male",100)
        self.visit("female",70)
        self.visit("unknown",10)
        self.client.post(self.admin_url,self.payment())
        male = GymSportUnit.objects.create(gym=self.gym,sport=self.sport,gender="male",work_days="0,1,2,3,4,5,6",
                                         open_time="06:00",close_time="23:00",visit_price=100)
        female = GymSportUnit.objects.create(gym=self.gym,sport=self.sport,gender="female",work_days="0,1,2,3,4,5,6",
                                   open_time="06:00",close_time="23:00",visit_price=70)
        self.gym.sport_units_enabled = True
        self.gym.save(update_fields=["sport_units_enabled"])
        access = GymStaffAccess.objects.create(user=self.staff,gym=self.gym,role="manager")
        access.sport_units.add(male)
        # Explicit permissions; do not rely on defaults accidentally.
        StaffPermission.objects.create(staff_access=access, code="finance.view")
        StaffPermission.objects.create(staff_access=access, code="attendance.view")
        self.api.force_authenticate(self.staff)
        response = self.api.get(self.settle_url)
        self.assertEqual(response.status_code,200,response.data)
        summary = response.data["summary"]
        self.assertEqual(response.data["scope"],"units")
        self.assertEqual(summary["earned_total"],100)
        self.assertEqual(summary["amount_settled"],100)
        self.assertEqual(summary["gender"]["female"]["amount"],0)
        self.assertEqual(summary["gender"]["unknown"]["amount"],0)
        self.assertIsNone(summary["balance"])
        self.assertIsNone(summary["paid_total"])
        self.assertEqual(response.data["payouts"],[])
        self.assertIsNone(response.data["weeks"][0]["payout"])
        self.assertEqual(self.api.get(self.visit_url).data["total"],1)
        for endpoint in (self.visit_url, self.settle_url):
            self.assertEqual(self.api.get(endpoint, {"unit_id":female.pk}).status_code,403)
            self.assertEqual(self.api.get(endpoint, {"unit_id":"invalid"}).status_code,400)
            self.assertEqual(self.api.get(endpoint, {"unit_id":male.pk}).status_code,200)
        self.api.force_authenticate(self.owner)
        owner_filtered = self.api.get(self.settle_url,{"unit_id":female.pk})
        self.assertEqual(owner_filtered.data["scope"],"units")
        self.assertEqual(owner_filtered.data["summary"]["earned_total"],70)
        self.assertIsNone(owner_filtered.data["summary"]["paid_total"])
        self.assertEqual(owner_filtered.data["payouts"],[])
        owner_visits = self.api.get(self.visit_url,{"unit_id":female.pk})
        self.assertEqual(owner_visits.data["total"],1)
        self.assertEqual(owner_visits.data["summary"]["earned_total"],70)
        self.assertEqual(self.api.get(self.settle_url).data["summary"]["earned_total"],180)

    def test_finance_only_has_no_customer_rows_attendance_only_no_finance(self):
        self.visit("male",100)
        GymStaffAccess.objects.create(user=self.accountant,gym=self.gym,role="accountant")
        GymStaffAccess.objects.create(user=self.reception,gym=self.gym,role="receptionist")
        self.api.force_authenticate(self.accountant)
        result=self.api.get(self.visit_url)
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data["results"],[])
        self.assertEqual(result.data["summary"]["earned_total"],100)
        self.api.force_authenticate(self.reception)
        result=self.api.get(self.visit_url)
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data["summary"],{"credits_used":1})
        self.assertEqual(self.api.get(self.settle_url).status_code,403)
        self.assertEqual(self.api.get(self.visit_url,{"settlement":"settled"}).status_code,400)

    def test_gateway_test_mode_excluded_and_actual_payout_report_shown(self):
        plan = Plan.objects.create(name="آزمایش",duration_days=7,token_count=1,price=100)
        for test, amount in ((False,123),(True,999)):
            PaymentTransaction.objects.create(user=self.owner, plan=plan, amount=amount,
                                              status="paid", provider="synthetic", is_test=test,
                                              verified_at=timezone.now())
        self.visit("male",180)
        self.client.post(self.admin_url,self.payment())
        report=self.client.get(reverse("platform_admin:reports"),{"from":self.period.isoformat()})
        self.assertEqual(report.context["revenue"],123)
        self.assertEqual(report.context["test_payment_amount"],999)
        self.assertEqual(report.context["payable_total"],180)
        self.assertEqual(report.context["paid_total"],180)
        self.assertEqual(report.context["per_gym"][0]["male_amount"],180)
        history=self.client.get(reverse("platform_admin:reports"),{"from":self.period.isoformat(),"format":"csv"})
        self.assertIn(b"male_amount_toman",history.content)

    def test_refund_report_preserves_original_income_and_subtracts_refund(self):
        tx = FinanceTransaction.objects.create(gym=self.gym,type="income",category="membership",amount=100,
                                                date=timezone.localdate(),created_by=self.owner)
        base=f"/api/gym-panel/gyms/{self.gym.pk}/finance/"
        refund={"original_transaction":tx.pk,"amount":40}
        self.assertEqual(self.api.post(base+"refunds/",refund,format="json").status_code,201)
        report=self.api.get(base+"reports/")
        self.assertEqual(report.data["daily"],{"income":100,"expense":40,"refunds":40,"net":60})
        self.assertEqual(self.api.post(base+"refunds/",dict(refund,amount=60),format="json").status_code,201)
        self.assertEqual(self.api.get(base+"reports/").data["daily"]["net"],0)
        self.assertEqual(self.api.post(base+"refunds/",dict(refund,amount=1),format="json").status_code,400)
        pending = FinanceTransaction.objects.create(gym=self.gym,type="income",category="membership",amount=100,
                                                  date=timezone.localdate(),status="pending")
        self.assertEqual(self.api.post(base+"refunds/",dict(refund,original_transaction=pending.pk),format="json").status_code,400)

    def test_partial_installment_replay_refund_and_deletion_guard(self):
        from uuid import uuid4
        customer = GymCustomer.objects.create(gym=self.gym, full_name="مشتری آزمایشی", phone="09120000000", source="manual", join_date=timezone.localdate())
        base = f"/api/gym-panel/gyms/{self.gym.pk}/finance/"
        request = {"customer": customer.pk, "total_price": 1000, "discount": 100,
                   "amount_paid": 200, "idempotency_key": str(uuid4())}
        result = self.api.post(base+"payments/",request,format="json")
        self.assertEqual(result.status_code,201,result.data)
        payment_id=result.data["id"]
        self.assertEqual(result.data["remaining_balance"],700)
        self.assertEqual(self.api.post(base+"payments/",request,format="json").status_code,200)
        self.assertEqual(self.api.post(base+"payments/",dict(request,total_price=1200),format="json").status_code,400)
        url=base+f"payments/{payment_id}/installments/"
        pay={"amount":300,"payment_method":"card","reference_number":"ABC-001","idempotency_key":str(uuid4())}
        result=self.api.post(url,pay,format="json")
        self.assertEqual(result.status_code,201,result.data)
        self.assertEqual(result.data["amount_paid"],500)
        self.assertEqual(result.data["net_paid"],500)
        self.assertEqual(result.data["remaining_balance"],400)
        self.assertEqual(len(result.data["installments"]),1)
        self.assertEqual(self.api.post(url,pay,format="json").status_code,200)
        self.assertEqual(self.api.post(url,dict(pay,amount=350),format="json").status_code,400)
        self.assertEqual(self.api.post(url,dict(pay,idempotency_key=str(uuid4())),format="json").status_code,400)
        self.assertEqual(self.api.post(url,dict(pay,idempotency_key=str(uuid4()),amount=500),format="json").status_code,400)
        tx=FinanceTransaction.objects.get(gym=self.gym,reference_number="ABC-001")
        refund={"original_transaction":tx.pk,"amount":100,"idempotency_key":str(uuid4())}
        self.assertEqual(self.api.post(base+"refunds/",refund,format="json").status_code,201)
        self.assertEqual(self.api.post(base+"refunds/",refund,format="json").status_code,200)
        self.assertEqual(self.api.post(base+"refunds/",dict(refund,amount=120),format="json").status_code,400)
        payment=self.api.get(url).data
        self.assertEqual(payment["refund_amount"],100)
        self.assertEqual(payment["net_paid"],400)
        self.assertEqual(payment["remaining_balance"],500)
        self.assertEqual(self.api.get(base+"reports/").data["daily"]["net"],400)
        self.assertEqual(self.api.get(base+"refunds/").data[0]["amount"],100)
        tx_list=self.api.get(base+"transactions/").data
        self.assertEqual(next(row for row in tx_list if row["id"]==tx.pk)["refundable_amount"],200)
        self.assertIn(self.api.delete(f"/api/gym-panel/gyms/{self.gym.pk}/members/{customer.pk}/").status_code,(400,409))
        customer.refresh_from_db()
        self.assertEqual(customer.payments.count(),1)
        self.assertEqual(FinanceTransaction.objects.filter(gym=self.gym).count(),2)
