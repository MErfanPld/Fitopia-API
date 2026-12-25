from datetime import timedelta
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from django.contrib.auth import get_user_model
from gym.models import Gym, GymFacility, SportCategory, Sport, GymCoach
from subscriptions.models import Plan, UserSubscription
from tokens.models import GymToken
from coach_panel.models import CoachPlan, CoachPlanSubscription, CoachPlanPayment
from blog.models import Article, Category
from accounts.models import SupportTicket
from .collection_tools import SPECS

User=get_user_model()


class CollectionToolsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin=User.objects.create_superuser(phone_number="09990000781",password="StrongWorkspace!123")
        cls.member=User.objects.create_user(phone_number="09990000782",password="StrongWorkspace!123",gender="female",full_name="کاربر الف")
        cls.other=User.objects.create_user(phone_number="09990000783",password="StrongWorkspace!123",gender="male",full_name="کاربر ب")
        cls.gym=Gym.objects.create(name="باشگاه آزمایشی",address="تهران",phone="0210000",latitude=35.7,longitude=51.4)
        cls.cat=SportCategory.objects.create(title="دسته متصل",slug="connected")
        cls.sport=Sport.objects.create(name="رشته متصل",category=cls.cat)
        cls.fac1=GymFacility.objects.create(title="قابل حذف")
        cls.fac2=GymFacility.objects.create(title="متصل")
        cls.gym.facilities.add(cls.fac2)
        cls.plan=Plan.objects.create(name="پلن تست",price=100000,duration_days=30,token_count=5)
        cls.sub=UserSubscription.objects.create(user=cls.member,plan=cls.plan,paid_amount=100000,end_date=timezone.now()+timedelta(days=30),tokens_total=5)
        cls.token=GymToken.objects.create(subscription=cls.sub,gym=cls.gym,status="used")
        cls.cp=CoachPlan.objects.create(name="پلن پولی ناقص",code="invalid-paid",price=0,is_active=False,student_limit=3)
        cls.free=CoachPlan.objects.create(name="رایگان تست",code="free-test",is_free=True,is_active=True)
        cls.article=Article.objects.create(title="مقاله تست",slug="workspace-test",category=Category.objects.create(name="تست"),excerpt="نمونه",body="محتوا")
        cls.ticket=SupportTicket.objects.create(user=cls.member,subject="سوال",message="پیام")
    def setUp(self):
        self.client.force_login(self.admin)
    def bulk(self,resource,action,ids):
        return self.client.post(reverse("platform_admin:bulk_action",args=[resource]),{"action":action,"ids":ids})
    def test_collection_pages_render_server_controls(self):
        for key,spec in SPECS.items():
            with self.subTest(key=key):
                r=self.client.get(reverse("platform_admin:"+spec.route))
                self.assertEqual(r.status_code,200)
                if spec.actions:self.assertContains(r,'id="panel-bulk-form"')
                if key!="gyms":self.assertContains(r,'id="collection-q"')
    def test_filters_search_status_roles_and_page_size(self):
        r=self.client.get(reverse("platform_admin:users_list"),{"q":"کاربر الف","role":"customer","gender":"female","active":"1","per_page":"50"})
        self.assertEqual([o.pk for o in r.context["page_obj"]],[self.member.pk])
        self.assertEqual(r.context["page_obj"].paginator.per_page,50)
        r=self.client.get(reverse("platform_admin:subscriptions_list"),{"status":"active","plan":self.plan.pk})
        self.assertEqual([o.pk for o in r.context["page_obj"]],[self.sub.pk])
    def test_bulk_requires_admin_post_csrf_and_allowlisted_action(self):
        url=reverse("platform_admin:bulk_action",args=["users"])
        self.assertEqual(self.client.get(url).status_code,405)
        ordinary=Client();ordinary.force_login(self.member)
        self.assertEqual(ordinary.post(url,{"action":"deactivate","ids":[self.other.pk]}).status_code,302)
        csrf=Client(enforce_csrf_checks=True);csrf.force_login(self.admin)
        self.assertEqual(csrf.post(url,{"action":"deactivate","ids":[self.other.pk]}).status_code,403)
        self.bulk("users","is_superuser",[self.other.pk]);self.other.refresh_from_db()
        self.assertFalse(self.other.is_superuser);self.assertTrue(self.other.is_active)
    def test_bulk_accounts_atomic_and_no_admin_self_changes(self):
        self.bulk("users","deactivate",[self.other.pk,self.admin.pk])
        self.other.refresh_from_db();self.admin.refresh_from_db()
        self.assertTrue(self.other.is_active);self.assertTrue(self.admin.is_active)
        self.bulk("users","deactivate",[self.other.pk])
        self.other.refresh_from_db();self.assertFalse(self.other.is_active)
        self.bulk("users","activate",[self.other.pk]);self.other.refresh_from_db();self.assertTrue(self.other.is_active)
    def test_bulk_delete_atomic_and_financial_history_preserved(self):
        self.bulk("facilities","delete",[self.fac1.pk,self.fac2.pk])
        self.assertTrue(GymFacility.objects.filter(pk=self.fac1.pk).exists())
        self.bulk("facilities","delete",[self.fac1.pk])
        self.assertFalse(GymFacility.objects.filter(pk=self.fac1.pk).exists())
        self.bulk("users","delete",[self.member.pk])
        self.assertTrue(User.objects.filter(pk=self.member.pk).exists())
        self.bulk("plans","delete",[self.plan.pk])
        self.bulk("subscriptions","delete",[self.sub.pk])
        self.bulk("tokens","delete",[self.token.pk])
        self.assertTrue(Plan.objects.filter(pk=self.plan.pk).exists())
        self.assertTrue(UserSubscription.objects.filter(pk=self.sub.pk).exists())
        self.assertTrue(GymToken.objects.filter(pk=self.token.pk).exists())
    def test_bulk_lifecycle_and_coach_plan_invariants(self):
        self.bulk("coach-plans","activate",[self.cp.pk]);self.cp.refresh_from_db();self.assertFalse(self.cp.is_active)
        self.bulk("coach-plans","deactivate",[self.free.pk]);self.free.refresh_from_db();self.assertTrue(self.free.is_active)
        self.bulk("coach-plans","delete",[self.free.pk]);self.assertTrue(CoachPlan.objects.filter(pk=self.free.pk).exists())
        self.bulk("articles","publish",[self.article.pk]);self.article.refresh_from_db();self.assertTrue(self.article.published);self.assertIsNotNone(self.article.published_at)
        self.bulk("articles","unpublish",[self.article.pk]);self.article.refresh_from_db();self.assertFalse(self.article.published)
        self.bulk("support","close",[self.ticket.pk]);self.ticket.refresh_from_db();self.assertEqual(self.ticket.status,"closed")
    def test_missing_and_excess_selection_rejected_atomically(self):
        self.bulk("users","deactivate",[self.other.pk,99999999]);self.other.refresh_from_db();self.assertTrue(self.other.is_active)
        self.bulk("users","deactivate",[self.other.pk]*101);self.other.refresh_from_db();self.assertTrue(self.other.is_active)
    def test_individual_crud_and_read_only_history(self):
        self.client.post(reverse("platform_admin:article_delete",args=[self.article.pk]));self.assertFalse(Article.objects.filter(pk=self.article.pk).exists())
        self.client.post(reverse("platform_admin:coach_plan_delete",args=[self.cp.pk]));self.assertFalse(CoachPlan.objects.filter(pk=self.cp.pk).exists())
        r=self.client.get(reverse("platform_admin:history_detail",args=["subscriptions",self.sub.pk]));self.assertEqual(r.status_code,200)
        for key in ["payments","visits","payouts","settlements","coach-payments"]:
            u=reverse("platform_admin:"+SPECS[key].route)
            self.assertEqual(self.client.get(u).status_code,200)
            self.assertEqual(self.client.post(reverse("platform_admin:bulk_action",args=[key]),{"action":"delete","ids":["1"]}).status_code,404)

    def test_coach_grant_and_only_admin_entitlement_may_end(self):
        GymCoach.objects.create(gym=self.gym,user=self.member,full_name="مربی آزمایشی",specialty="بدنسازی")
        plan=CoachPlan.objects.create(name="پلن معتبر",code="paid-valid",price=100000,is_active=True,student_limit=10,features=["test"])
        r=self.client.post(reverse("platform_admin:coach_plan_grant"),{"identifier":self.member.phone_number,"plan":plan.pk,"confirm":"on"})
        self.assertEqual(r.status_code,302)
        sub=CoachPlanSubscription.objects.get(user=self.member,plan=plan)
        self.assertEqual(sub.source,"admin")
        self.assertFalse(CoachPlanPayment.objects.filter(user=self.member).exists())
        paid=CoachPlanSubscription.objects.create(user=self.member,plan=plan,starts_at=timezone.now(),ends_at=timezone.now()+timedelta(days=30),source="purchase")
        self.bulk("coach-subscriptions","expire-admin",[sub.pk,paid.pk])
        sub.refresh_from_db();self.assertGreater(sub.ends_at,timezone.now())
        self.bulk("coach-subscriptions","expire-admin",[sub.pk])
        sub.refresh_from_db();paid.refresh_from_db()
        self.assertLessEqual(sub.ends_at,timezone.now());self.assertGreater(paid.ends_at,timezone.now())
        from django.contrib.admin.models import LogEntry
        self.assertTrue(LogEntry.objects.filter(user=self.admin,object_id=str(sub.pk),change_message__icontains="Platform").exists())
