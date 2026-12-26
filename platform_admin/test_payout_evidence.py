from datetime import datetime,timedelta
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from gym.models import Gym,GymPayout,GymPayoutEvidence,GymWeeklySettlement
from gym.settlements import week_start
from gym_panel.models import GymStaffAccess,GymVisit
from users.models import User
from .payout_test_fixtures import receipt,CARD,IBAN

class PayoutEvidenceTests(TestCase):
    def setUp(self):
        self.gym=Gym.objects.create(name="QA",address="QA",phone="1",latitude=1,longitude=1)
        self.owner=User.objects.create_user(phone_number="09120000981",gender="male",is_staff_user=True)
        self.staff=User.objects.create_user(phone_number="09120000982",gender="male",is_staff_user=True)
        GymStaffAccess.objects.create(user=self.owner,gym=self.gym,role="owner")
        GymStaffAccess.objects.create(user=self.staff,gym=self.gym,role="accountant")
        self.admin=User.objects.create_superuser(phone_number="09120000983")
        self.client.force_login(self.admin)
        self.owner_api=APIClient();self.owner_api.force_authenticate(self.owner)
        self.staff_api=APIClient();self.staff_api.force_authenticate(self.staff)
        self.base=f"/api/gym-panel/gyms/{self.gym.pk}/fitopia/"
        self.url=reverse("platform_admin:gym_account",args=[self.gym.pk])
        self.period=week_start(timezone.localdate())-timedelta(days=14)
        when=timezone.make_aware(datetime.combine(self.period,datetime.min.time()).replace(hour=12))
        for gender,price in (("male",90),("female",110)):
            v=GymVisit.objects.create(gym=self.gym,source="token",settlement_gender=gender,price=price)
            GymVisit.objects.filter(pk=v.pk).update(created_at=when,check_in_at=when)
        self.payload=dict(action="confirm_week",period_start=str(self.period),amount=200,reference="QA-FAKE-TRANSFER",
                          paid_at=(self.period+timedelta(days=7)).isoformat()+"T12:00")
    def test_visible_payment_form_eligible_period_and_no_false_partial(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'id="weekly-payment-form"')
        self.assertContains(response, 'name="amount" id="weekly-amount" type="number"')
        self.assertContains(response, 'name="receipt" id="weekly-receipt"')
        self.assertContains(response, 'name="note" id="weekly-note"')
        self.assertEqual(response.context["selected_period"], self.period.isoformat())
        self.assertEqual([w["start"] for w in response.context["payable_weeks"]], [self.period])
        current = week_start(timezone.localdate())
        visit = GymVisit.objects.create(gym=self.gym,source="token",price=500,settlement_gender="male")
        now=timezone.now()
        GymVisit.objects.filter(pk=visit.pk).update(created_at=now,check_in_at=now)
        response = self.client.get(self.url, {"period":current.isoformat()})
        self.assertEqual(response.context["selected_period"],self.period.isoformat())
        self.assertEqual(len(response.context["payable_weeks"]),1)
        self.owner_api.put(self.base+"bank-account/",{"card":CARD,"iban":IBAN},format="json")
        response=self.client.post(self.url,dict(self.payload,amount=199,receipt=receipt()),follow=True)
        self.assertContains(response,"مبلغ واقعی واردشده با سهم قطعی هفته برابر نیست.")
        self.assertFalse(GymPayout.objects.exists())
        self.client.post(self.url,dict(self.payload,receipt=receipt(),note="QA confirmed actual transfer"))
        self.assertEqual(GymPayout.objects.get().note,"QA confirmed actual transfer")
        response=self.client.get(self.url)
        self.assertEqual(response.context["payable_weeks"],[])
        self.assertContains(response,"در حال حاضر دوره بسته و پرداخت‌نشده با مبلغ مثبت وجود ندارد.")
        self.assertContains(response,"<fieldset disabled>",html=False)

    def test_owner_bank_receipt_close_and_authorization(self):
        u=self.base+"bank-account/"
        self.assertEqual(self.staff_api.put(u,{"card":CARD,"iban":IBAN},format="json").status_code,403)
        self.assertEqual(self.owner_api.put(u,{"card":"6037997512345678","iban":IBAN},format="json").status_code,400)
        self.assertEqual(self.owner_api.put(u,{"card":CARD,"iban":"IR123"},format="json").status_code,400)
        self.client.post(self.url,dict(self.payload,receipt=receipt()))
        self.assertFalse(GymPayout.objects.exists())
        saved=self.owner_api.put(u,{"card":CARD,"iban":IBAN},format="json")
        self.assertEqual(saved.status_code,200);self.assertTrue(saved.data["configured"])
        self.assertNotIn(CARD,str(saved.data));self.assertNotIn(CARD.encode(),bytes(self.gym.bank_account.encrypted_details))
        self.client.post(self.url,{"action":"schedule","weekday":5})
        self.assertEqual(self.owner_api.get(u).data["payout_weekday"],5)
        for payload in (self.payload,dict(self.payload,receipt=SimpleUploadedFile("fake.png",b"x",content_type="image/png")),dict(self.payload,amount=199,receipt=receipt()),dict(self.payload,period_start=str(week_start(timezone.localdate())),receipt=receipt())):
            self.client.post(self.url,payload)
        self.assertFalse(GymPayout.objects.exists())
        self.client.post(self.url,dict(self.payload,receipt=receipt()))
        payout=GymPayout.objects.get()
        self.assertEqual(GymWeeklySettlement.objects.get().amount,200)
        self.assertTrue(GymPayoutEvidence.objects.filter(payout=payout).exists())
        self.client.post(self.url,dict(self.payload,receipt=receipt()))
        self.assertEqual(GymPayout.objects.count(),1)
        data=self.owner_api.get(self.base+"settlements/").data
        self.assertEqual(data["summary"]["amount_settled"],200)
        self.assertEqual(data["summary"]["sports"]["female"]["unknown"]["amount_settled"],110)
        self.assertEqual(data["summary"]["sports"]["male"]["unknown"]["amount_unsettled"],0)
        self.assertTrue(data["payouts"][0]["has_receipt"])
        url=self.base+f"payouts/{payout.pk}/receipt/"
        res=self.owner_api.get(url)
        self.assertEqual(res.status_code,200);self.assertTrue(res.content.startswith(b"\xff\xd8"));self.assertIn("no-store",res["Cache-Control"])
        self.assertEqual(self.staff_api.get(url).status_code,403)
        # Managers and owners from other gyms do not inherit payout receipt access.
        access=GymStaffAccess.objects.get(user=self.staff,gym=self.gym)
        access.role="manager";access.save(update_fields=["role"])
        self.assertEqual(self.staff_api.get(url).status_code,403)
        other=Gym.objects.create(name="Other",address="QA",phone="2",latitude=2,longitude=2)
        GymStaffAccess.objects.create(user=self.staff,gym=other,role="owner")
        self.assertEqual(self.staff_api.get(f"/api/gym-panel/gyms/{other.pk}/fitopia/payouts/{payout.pk}/receipt/").status_code,404)
        self.assertEqual(APIClient().get(url).status_code,401)
        # Same sanitized image with a different period and reference is denied.
        earlier=self.period-timedelta(days=7)
        visit=GymVisit.objects.create(gym=self.gym,source="token",price=200,settlement_gender="male")
        when=timezone.make_aware(datetime.combine(earlier,datetime.min.time()).replace(hour=12))
        GymVisit.objects.filter(pk=visit.pk).update(created_at=when,check_in_at=when)
        self.client.post(self.url,dict(self.payload,period_start=str(earlier),reference="SECOND-FAKE-REF",
                                       paid_at=(earlier+timedelta(days=7)).isoformat()+"T12:00",receipt=receipt()))
        self.assertEqual(GymPayout.objects.count(),1)
        self.assertEqual(self.client.get(reverse("platform_admin:gym_payout_receipt",args=[self.gym.pk,payout.pk])).status_code,200)
        self.assertEqual(self.client.get(reverse("platform_admin:weekly_payouts")).status_code,200)
