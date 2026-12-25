"""One explicit registry for admin list filters and safe bulk operations.

No model names, ORM paths, field names, or actions are accepted from the client
unless they are enumerated here. Historical/financial records remain immutable.
"""
from dataclasses import dataclass, field
from functools import reduce
from operator import or_
from django.contrib import messages
from django.contrib.admin.models import LogEntry, CHANGE, DELETION
from django.contrib.contenttypes.models import ContentType
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError, ObjectDoesNotExist
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from accounts.models import SupportTicket
from blog.models import Article, Category, Tag
from coach_panel.models import CoachPlan, CoachPlanPayment, CoachPlanSubscription
from core.models import HomeSlider
from gym.models import Gym, GymCoach, GymFacility, GymReview, Sport, SportCategory, GymPayout, GymWeeklySettlement
from gym_panel.models import GymChangeRequest, GymTicketMessage, GymVisit
from landing.models import GymPartnershipRequest, Partner, Testimonial
from subscriptions.models import Plan, UserSubscription, PaymentTransaction
from tokens.models import GymToken
from .decorators import platform_staff_required
from .jalali import panel_date

User = get_user_model()
BOOL = (("1", "فعال / بله"), ("0", "غیرفعال / خیر"))
DELETE = ("delete", "حذف موارد انتخاب‌شده (فقط بدون سابقه وابسته)")
ACTIVE = (("activate", "فعال کردن"), ("deactivate", "غیرفعال کردن"))
MODES = (("publish", "انتشار"), ("unpublish", "بازگردانی به پیش‌نویس"))
MAX_SELECTION = 100

@dataclass(frozen=True)
class Collection:
    model: type
    route: str
    search: tuple
    actions: tuple
    filters: tuple = ()
    date: str = ""
    sort: dict = field(default_factory=dict)
    default_status: str = ""

def active(field_name="is_active"):
    return ("active", "وضعیت", field_name, BOOL)

def sel(key, label, lookup, choices):
    return (key, label, lookup, tuple(choices))

def rel(key, label, lookup, model, title):
    return (key, label, lookup, (model, title))

def by_name(field_name):
    return {"name": (field_name,"pk"), "name-desc": ("-"+field_name,"pk")}

def by_date(field_name):
    return {"newest": ("-"+field_name,"-pk"), "oldest": (field_name,"pk")}

SPECS = {
 "users": Collection(User,"users_list",("full_name","phone_number","username"),ACTIVE+(DELETE,),
    (active(),sel("gender","جنسیت","gender",(("male","آقا"),("female","خانم"))),sel("role","نوع حساب","role",(("customer","کاربر"),("owner","باشگاه‌دار"),("staff","ادمین")))),"created_at",by_date("created_at")),
 "gyms": Collection(Gym,"gyms_list",("name","address","phone","phone_secondary"),ACTIVE+(DELETE,),sort=by_name("name")),
 "facilities": Collection(GymFacility,"facilities_list",("title",),(DELETE,),sort=by_name("title")),
 "categories": Collection(SportCategory,"categories_list",("title","slug"),(DELETE,),sort=by_name("title")),
 "sports": Collection(Sport,"sports_list",("name","category__title"),(DELETE,),(rel("category","دسته‌بندی","category_id",SportCategory,"title"),),sort=by_name("name")),
 "coaches": Collection(GymCoach,"coaches_list",("full_name","specialty","gym__name"),ACTIVE+(DELETE,),(active(),rel("gym","باشگاه","gym_id",Gym,"name")),sort=by_name("full_name")),
 "tokens": Collection(GymToken,"tokens_list",("token_code","subscription__user__full_name","subscription__user__phone_number","gym__name"),(("expire","انقضای توکن‌های فعال"),),(sel("status","وضعیت","status",GymToken.STATUS_CHOICES),rel("gym","باشگاه","gym_id",Gym,"name")),"issued_at",by_date("issued_at")),
 "plans": Collection(Plan,"plans_list",("name","description"),ACTIVE+(DELETE,),(active(),),"created_at",{"price-low":("price","pk"),"price-high":("-price","pk"),**by_name("name")}),
 "coach-plans": Collection(CoachPlan,"coach_plans_list",("name","description","code"),ACTIVE+(DELETE,),(active(),sel("free","رایگان","is_free",BOOL)),sort={"price-low":("price","pk"),"price-high":("-price","pk"),**by_name("name")}),
 "subscriptions": Collection(UserSubscription,"subscriptions_list",("user__full_name","user__phone_number","plan__name"),(("cancel","لغو اشتراک فعال"),("expire","انقضای اشتراک و ثبت تخفیف")),(sel("status","وضعیت","status",UserSubscription.STATUS_CHOICES),rel("plan","پلن","plan_id",Plan,"name")),"created_at",by_date("created_at")),
 "sliders": Collection(HomeSlider,"sliders_list",("title","description"),ACTIVE+(DELETE,),(active(),),"created_at",by_date("created_at")),
 "reviews": Collection(GymReview,"reviews_list",("comment","name","gym__name"),(DELETE,),(sel("rating","امتیاز","rating",tuple((str(i),f"{i} ستاره") for i in range(1,6))),rel("gym","باشگاه","gym_id",Gym,"name")),"created_at",by_date("created_at")),
 "articles": Collection(Article,"article_list",("title","category__name","tags__name","author"),MODES+(DELETE,),(sel("published","انتشار","published",(("1","منتشر شده"),("0","پیش‌نویس"))),rel("category","دسته‌بندی","category_id",Category,"name")),"updated_at",by_date("updated_at")),
 "article-categories": Collection(Category,"article_categories",("name",),(DELETE,),sort=by_name("name")),
 "article-tags": Collection(Tag,"article_tags",("name",),(DELETE,),sort=by_name("name")),
 "testimonials": Collection(Testimonial,"testimonial_list",("name","role","text"),ACTIVE+(DELETE,),(active(),),"created_at",by_date("created_at")),
 "partners": Collection(Partner,"partner_list",("name",),ACTIVE+(DELETE,),(active(),),sort=by_name("name")),
 "partnerships": Collection(GymPartnershipRequest,"partnership_requests",("gym_name","owner_name","phone","city"),(("contacted","ثبت وضعیت تماس‌گرفته‌شده"),("done","تکمیل درخواست"),("rejected","رد درخواست")),(sel("status","وضعیت","status",GymPartnershipRequest.STATUS_CHOICES),),"created_at",by_date("created_at")),
 "support": Collection(SupportTicket,"support_tickets",("subject","message","user__full_name","user__phone_number"),(("close","بستن تیکت‌ها"),("reopen","بازکردن تیکت‌های بسته")),(sel("status","وضعیت","status",SupportTicket.STATUS_CHOICES),),"created_at",by_date("created_at")),
 "tickets": Collection(GymChangeRequest,"tickets_list",("gym__name","requested_by__full_name","requested_by__phone_number"),(("reject","رد تیکت‌های در انتظار"),),(sel("status","وضعیت","status",GymChangeRequest.STATUS_CHOICES),sel("type","نوع درخواست","request_type",GymChangeRequest.TYPE_CHOICES)),"created_at",by_date("created_at"),"pending"),
}
# Read-only operational history is available in dedicated filtered lists.
SPECS.update({
 "payments": Collection(PaymentTransaction,"history_payments",("user__full_name","user__phone_number","plan__name"),(),(sel("status","وضعیت","status",PaymentTransaction.STATUS_CHOICES),rel("plan","پلن","plan_id",Plan,"name")),"created_at",by_date("created_at")),
 "visits": Collection(GymVisit,"history_visits",("gym__name","guest_name","guest_phone","sport__name"),(),(sel("source","منبع","source",GymVisit.SOURCE_CHOICES),rel("gym","باشگاه","gym_id",Gym,"name")),"created_at",by_date("created_at")),
 "payouts": Collection(GymPayout,"history_payouts",("gym__name","reference"),(),(rel("gym","باشگاه","gym_id",Gym,"name"),),"paid_at",by_date("paid_at")),
 "settlements": Collection(GymWeeklySettlement,"history_settlements",("gym__name",),(),(rel("gym","باشگاه","gym_id",Gym,"name"),),"confirmed_at",by_date("confirmed_at")),
 "coach-payments": Collection(CoachPlanPayment,"history_coach_payments",("user__full_name","user__phone_number","plan__name"),(),(sel("status","وضعیت","status",CoachPlanPayment.STATUS),rel("plan","پلن","plan_id",CoachPlan,"name")),"created_at",by_date("created_at")),
 "coach-subscriptions": Collection(CoachPlanSubscription,"history_coach_subscriptions",("user__full_name","user__phone_number","plan__name"),(("expire-admin","پایان اشتراک اعطایی مدیر"),),(sel("source","منبع","source",CoachPlanSubscription.SOURCES),rel("plan","پلن","plan_id",CoachPlan,"name")),"created_at",by_date("created_at")),
})

ROUTES={spec.route:key for key,spec in SPECS.items()}
ROUTES.update(article_categories_edit="article-categories",article_tags_edit="article-tags")
SORT_LABELS={"name":"نام صعودی","name-desc":"نام نزولی","newest":"جدیدترین","oldest":"قدیمی‌ترین","price-low":"ارزان‌ترین","price-high":"گران‌ترین"}
DIGITS=str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩","01234567890123456789")

def ui_for(request, qs, per_page):
    """Apply allowlisted server-side filters before pagination, not in browser."""
    key=ROUTES.get(getattr(getattr(request,"resolver_match",None),"url_name",None))
    if not key or qs.model is not SPECS[key].model:
        return qs,per_page
    spec=SPECS[key]
    q=request.GET.get("q","").strip()[:200]
    # The gym directory already implements its own search/filter form.
    if q and key!="gyms":
        qs=qs.filter(reduce(or_,(Q(**{path+"__icontains":q}) for path in spec.search))).distinct()
    controls=[]
    default_per_page=per_page
    expanded=False
    for name,label,lookup,options in spec.filters:
        value=request.GET.get(name,spec.default_status if name=="status" else "")
        if len(options)==2 and isinstance(options[0],type):
            model,title=options
            # A bounded selector; the q field also searches related names.
            options=[(str(pk),caption) for pk,caption in model.objects.order_by(title).values_list("pk",title)[:200]]
            # Preserve a valid selected value beyond the first 200 options.
            if value.isascii() and value.isdigit() and len(value)<=10 and value not in dict(options):
                chosen=model.objects.filter(pk=int(value)).values_list("pk",title).first()
                if chosen:options.append((str(chosen[0]),chosen[1]))
        options=[(str(v),str(l)) for v,l in options]
        valid_values=dict(options)
        if value in valid_values:
            expanded=True
            if lookup=="role":
                rule={"customer":Q(is_staff=False,is_superuser=False,is_staff_user=False),
                      "owner":Q(is_staff=False,is_superuser=False,is_staff_user=True),
                      "staff":Q(is_staff=True)|Q(is_superuser=True)}[value]
                qs=qs.filter(rule)
            else:
                qs=qs.filter(**{lookup:value in ("1",) if lookup in ("is_active","is_free","published") else value})
        else:value=""
        controls.append({"name":name,"label":label,"options":[{"value":v,"label":l,"selected":v==value} for v,l in options]})
    dates={}
    errors=[]
    if spec.date:
        for param,op in (("date_from","gte"),("date_to","lte")):
            value=request.GET.get(param,"").strip()[:16]
            dates[param]=value
            if value:
                expanded=True
                try:d=panel_date(value.translate(DIGITS))
                except (ValueError,TypeError,OverflowError):d=None
                if d:qs=qs.filter(**{f"{spec.date}__date__{op}":d})
                else:errors.append("تاریخ وارد شده معتبر نیست؛ نمونه: ۱۴۰۵/۰۱/۰۱")
    sort=request.GET.get("sort","")
    if sort in spec.sort:
        qs=qs.order_by(*spec.sort[sort]);expanded=True
    size=request.GET.get("per_page",str(per_page))
    allowed=("20","30","50","100")
    if size in allowed:per_page=int(size)
    if per_page!=default_per_page:expanded=True
    request.panel_collection={"key":key,"list_url":reverse("platform_admin:"+spec.route),"clear_url":reverse("platform_admin:"+spec.route)+("?status=" if spec.default_status else ""),"q":q,
        "controls":controls,"dates":dates,"expanded":expanded,"errors":errors,"sorts":[{"value":v,"label":SORT_LABELS[v],"selected":v==sort} for v in spec.sort],
        "sizes":[{"value":v,"selected":int(v)==per_page} for v in allowed],"actions":spec.actions}
    return qs,per_page

def collection_context(request):
    return {"collection":getattr(request,"panel_collection",None)}

def has_dependencies(obj):
    """Conservative: refuse deleting a referenced entity rather than cascade history."""
    for rel in obj._meta.related_objects:
        accessor=rel.get_accessor_name()
        if not accessor or accessor.endswith("+"):
            continue
        try: related=getattr(obj,accessor)
        except ObjectDoesNotExist: continue
        if hasattr(related,"exists"):
            if related.exists():return True
        elif related is not None:return True
    # Hidden related names (related_name='+') aren't in related_objects.
    # Inspect the public model graph for FK/O2O rows referring to this object.
    from django.apps import apps
    for model in apps.get_models():
        for f in model._meta.concrete_fields:
            if not f.is_relation or not (f.many_to_one or f.one_to_one):continue
            if f.remote_field.model is obj.__class__ and f.remote_field.hidden:
                if model._base_manager.filter(**{f.attname:obj.pk}).exists():return True
    return False

GUARDED={"users","gyms","facilities","categories","sports","coaches","plans","coach-plans","article-categories","article-tags"}

def safe_delete(key,obj,actor):
    if key=="users" and (obj.pk==actor.pk or obj.is_staff or obj.is_superuser):
        raise ValidationError("حذف گروهی حساب مدیران مجاز نیست.")
    if key=="coach-plans" and obj.is_free:
        raise ValidationError("پلن رایگان پیش‌فرض قابل حذف نیست.")
    if key in GUARDED and has_dependencies(obj):
        raise ValidationError("حداقل یکی از موارد دارای دادهٔ وابسته است؛ حذف انجام نشد.")
    obj.delete()

def validate_action(key,obj,action,actor):
    if key=="users" and (obj.pk==actor.pk or obj.is_staff or obj.is_superuser):
        raise ValidationError("عملیات گروهی روی مدیران یا حساب خود مجاز نیست.")
    if action=="delete" and key=="coach-plans" and obj.is_free:
        raise ValidationError("پلن رایگان پیش‌فرض قابل حذف نیست.")
    if action=="delete" and key in GUARDED and has_dependencies(obj):
        raise ValidationError("حداقل یکی از موارد دارای دادهٔ وابسته است؛ حذف انجام نشد.")
    if key=="coach-plans":
        if obj.is_free and action in ("delete","deactivate"):
            raise ValidationError("پلن رایگان پیش‌فرض قابل حذف یا غیرفعال‌کردن نیست.")
        if action=="activate" and not obj.is_free and (not obj.price or not obj.features or 0<obj.student_limit<=2):
            raise ValidationError("ابتدا قیمت، ویژگی‌ها و سقف معتبر پلن پولی را تنظیم کنید.")
    if key in ("tokens","subscriptions") and action in ("cancel","expire") and obj.status!="active":
        raise ValidationError("فقط موارد فعال را برای لغو یا انقضا انتخاب کنید.")
    if key=="coach-subscriptions" and action=="expire-admin" and (obj.source!="admin" or obj.ends_at<=timezone.now()):
        raise ValidationError("فقط اشتراک اعطاییِ منقضی‌نشده توسط مدیر قابل پایان‌دادن است.")
    if key=="tickets" and action=="reject" and obj.status!="pending":
        raise ValidationError("فقط تیکت‌های در انتظار قابل رد هستند.")
    if key=="support" and action=="reopen" and obj.status!="closed":
        raise ValidationError("فقط تیکت‌های بسته قابل بازگشایی هستند.")
    if key=="articles" and action=="publish":
        obj.full_clean()

def apply_action(key,obj,action,actor):
    if action=="delete":
        safe_delete(key,obj,actor)
    elif action in ("activate","deactivate"):
        name="is_open" if key=="gyms" else "is_active"
        setattr(obj,name,action=="activate")
        obj.save(update_fields=[name])
    elif key=="articles" and action in ("publish","unpublish"):
        obj.published=action=="publish"
        obj.save(update_fields=["published","updated_at"])
    elif key=="subscriptions" and action=="expire":
        obj.expire()
    elif key=="subscriptions" and action=="cancel":
        obj.status="cancelled";obj.save(update_fields=["status"])
        from realtime.events import publish_subscription_changed
        transaction.on_commit(lambda uid=obj.user_id:publish_subscription_changed(uid,reason="cancelled"))
    elif key=="tokens" and action=="expire":
        # Redis side effects must occur only after the locked DB changes commit.
        from tokens.redis_store import delete_token
        from realtime.events import publish_token_expired
        obj.status="expired";obj.save(update_fields=["status"])
        transaction.on_commit(lambda token=obj: (delete_token(token.token_code), publish_token_expired(token,reason="expired")))
    elif key=="tickets" and action=="reject":
        obj.status="rejected";obj.reviewed_at=timezone.now()
        obj.save(update_fields=["status","reviewed_at"])
        GymTicketMessage.objects.create(ticket=obj,sender_role="admin",sender=actor,message="تیکت توسط مدیر در عملیات گروهی رد شد.")
    elif key=="coach-subscriptions" and action=="expire-admin":
        obj.ends_at=max(obj.starts_at,timezone.now());obj.save(update_fields=["ends_at"])
    elif key=="support" and action in ("close","reopen"):
        obj.status="closed" if action=="close" else "open"
        obj.save(update_fields=["status"])
    elif key=="partnerships" and action in ("contacted","done","rejected"):
        obj.status=action;obj.save(update_fields=["status"])
    else:raise ValidationError("عملیات مجاز نیست.")

@platform_staff_required
@require_POST
def bulk_action(request,resource):
    spec=SPECS.get(resource)
    if not spec or not spec.actions:raise Http404
    target="platform_admin:"+spec.route
    action=request.POST.get("action","")
    raw=request.POST.getlist("ids")
    if action not in dict(spec.actions) or not raw or len(raw)>MAX_SELECTION or any(not v.isascii() or not v.isdigit() or len(v)>10 or int(v)<1 for v in raw):
        messages.error(request,"عملیات یا تعداد موارد انتخاب‌شده معتبر نیست.")
        return redirect(target)
    ids=set(map(int,raw))
    try:
        with transaction.atomic():
            rows=list(spec.model.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
            if len(rows)!=len(ids):
                raise ValidationError("یک یا چند مورد دیگر موجود نیستند.")
            for obj in rows:validate_action(resource,obj,action,request.user)
            content_type=ContentType.objects.get_for_model(spec.model)
            for obj in rows:
                object_id=str(obj.pk)
                apply_action(resource,obj,action,request.user)
                LogEntry.objects.create(user=request.user,content_type=content_type,object_id=object_id,
                    object_repr=f"{spec.model._meta.verbose_name} #{object_id}",
                    action_flag=DELETION if action=="delete" else CHANGE,
                    change_message=f"Platform bulk: {resource}/{action}")
    except ValidationError as exc:
        messages.error(request,"عملیات انجام نشد: "+"؛ ".join(exc.messages))
    except (IntegrityError,ProtectedError):
        messages.error(request,"عملیات انجام نشد؛ برای یکی از موارد دادهٔ وابسته وجود دارد.")
    else:
        messages.success(request,f"عملیات روی {len(ids)} مورد انجام شد.")
    return redirect(target)
