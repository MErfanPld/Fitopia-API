from django.db import transaction
from django.contrib import messages
from django.core.cache import cache
from django.utils.http import url_has_allowed_host_and_scheme
from django.contrib.auth import get_user_model, login, logout
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from gym.models import Gym, GymImage, GymPeakWindow, GymDayHours, Sport
from gym_panel.models import GymChangeRequest, GymStaffAccess, GymTicketMessage
from subscriptions.models import Plan, UserSubscription
from tokens.models import GymToken

from .jalali import jalali
from .decorators import platform_staff_required
from .user_security import SafeUserEditForm, may_manage_platform_account
from .forms import GymForm, GymStaffEditForm, LoginForm, PlanForm, TicketReviewForm

User = get_user_model()


def _paginate(request, qs, per_page=20):
    from .collection_tools import ui_for
    qs, per_page = ui_for(request, qs, per_page)
    paginator = Paginator(qs, per_page)
    return paginator.get_page(request.GET.get("page"))


def _save_gallery(form, gym, created_rows):
    """Use only the files that passed the bound GymForm."""
    count = 0
    for f in form.cleaned_data.get("gallery_images", []):
        if f:
            row = GymImage(gym=gym, image=f)
            created_rows.append(row)
            row.save()
            count += 1
    return count


LOGIN_MAX_FAILURES = 10
LOGIN_LOCK_SECONDS = 15 * 60


def _login_key(request):
    ip = request.META.get("REMOTE_ADDR", "unknown")
    return f"platform_admin_login_fail:{ip}"


def _login_blocked(request):
    return (cache.get(_login_key(request)) or 0) >= LOGIN_MAX_FAILURES


def _login_failed(request):
    key = _login_key(request)
    cache.add(key, 0, LOGIN_LOCK_SECONDS)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, LOGIN_LOCK_SECONDS)


@require_http_methods(["GET", "POST"])
def login_view(request):
    if request.user.is_authenticated and (request.user.is_staff or request.user.is_superuser):
        return redirect("platform_admin:dashboard")

    form = LoginForm(request.POST or None)
    if request.method == "POST" and _login_blocked(request):
        messages.error(request, "تعداد تلاش‌های ناموفق زیاد است؛ چند دقیقه بعد دوباره تلاش کنید.")
        return render(request, "platform_admin/login.html", {"form": form}, status=429)
    if request.method == "POST" and form.is_valid():
        identifier = form.cleaned_data["username"].strip()
        password = form.cleaned_data["password"]
        user = User.objects.filter(
            Q(phone_number=identifier) | Q(username=identifier)
        ).first()
        if user and user.check_password(password):
            if not (user.is_staff or user.is_superuser):
                messages.error(request, "این حساب دسترسی ادمین پلتفرم ندارد.")
            elif not user.is_active:
                messages.error(request, "حساب کاربری غیرفعال است.")
            else:
                login(
                    request,
                    user,
                    backend="django.contrib.auth.backends.ModelBackend",
                )
                cache.delete(_login_key(request))
                messages.success(request, f"خوش آمدید، {user.full_name or user}")
                next_url = request.GET.get("next") or ""
                if next_url and url_has_allowed_host_and_scheme(
                    next_url,
                    allowed_hosts={request.get_host()},
                    require_https=request.is_secure(),
                ):
                    return redirect(next_url)
                return redirect("platform_admin:dashboard")
        else:
            _login_failed(request)
            messages.error(request, "نام کاربری یا رمز اشتباه است.")

    return render(request, "platform_admin/login.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, "با موفقیت خارج شدید.")
    return redirect("platform_admin:login")


def _daily_series(qs, date_field, days, value=None):
    """سری روزانهٔ ۱۴روز اخیر: تعداد یا مجموع."""
    from django.db.models import Count, Sum
    from django.db.models.functions import TruncDate

    today = timezone.localdate()
    start = today - timezone.timedelta(days=days - 1)
    agg = Sum(value) if value else Count("id")
    rows = (
        qs.filter(**{f"{date_field}__date__gte": start})
        .annotate(d=TruncDate(date_field))
        .values("d").annotate(v=agg)
    )
    by_day = {r["d"]: r["v"] or 0 for r in rows}
    labels, data = [], []
    for i in range(days):
        d = start + timezone.timedelta(days=i)
        labels.append(jalali(d, "%m/%d"))
        data.append(by_day.get(d, 0))
    return labels, data


def _delta(cur, prev):
    if prev == 0:
        return {"pct": None if cur > 0 else 0, "dir": "up" if cur > 0 else "flat"}
    pct = round((cur - prev) * 100 / prev)
    return {"pct": abs(pct), "dir": "up" if pct > 0 else ("down" if pct < 0 else "flat")}


@platform_staff_required
def dashboard(request):
    from django.db.models import Count, Sum
    from gym_panel.models import GymVisit
    from gym.models import GymPayout
    from gym.settlements import token_visits
    from .user_roles import directory_queryset, directory_rule
    from accounts.models import SupportTicket
    import jdatetime

    now = timezone.now()
    today = timezone.localdate()
    memberships = GymStaffAccess.objects.filter(user__is_active=True, user__is_staff_user=True, is_active=True).filter(
        Q(start_date__isnull=True) | Q(start_date__lte=today),
        Q(end_date__isnull=True) | Q(end_date__gte=today),
    )
    visits = token_visits(GymVisit.objects.all())
    earned = dict(visits.values("gym_id").annotate(total=Sum("price", default=0)).order_by().values_list("gym_id", "total"))
    paid = dict(GymPayout.objects.values("gym_id").annotate(total=Sum("amount", default=0)).order_by().values_list("gym_id", "total"))
    outstanding = {gym: total - (paid.get(gym, 0) or 0) for gym, total in earned.items()}

    d7, d14 = now - timezone.timedelta(days=7), now - timezone.timedelta(days=14)
    users_7 = User.objects.filter(created_at__gte=d7).count()
    users_p7 = User.objects.filter(created_at__gte=d14, created_at__lt=d7).count()
    from subscriptions.models import PaymentTransaction
    subs_q = PaymentTransaction.objects.filter(status=PaymentTransaction.STATUS_PAID,
                                                is_test=False, verified_at__isnull=False)
    from coach_panel.models import CoachPlanPayment
    coach_payments = CoachPlanPayment.objects.filter(status="paid", is_test=False, verified_at__isnull=False)
    def verified_amount(qs, **conditions):
        return qs.filter(**conditions).aggregate(s=Sum("amount", default=0))["s"]
    athlete_rev_7 = verified_amount(subs_q, verified_at__gte=d7)
    coach_rev_7 = verified_amount(coach_payments, verified_at__gte=d7)
    rev_7 = athlete_rev_7 + coach_rev_7
    rev_p7 = verified_amount(subs_q, verified_at__gte=d14, verified_at__lt=d7) + verified_amount(
        coach_payments, verified_at__gte=d14, verified_at__lt=d7)
    tok_7 = GymToken.objects.filter(issued_at__gte=d7).count()
    tok_p7 = GymToken.objects.filter(issued_at__gte=d14, issued_at__lt=d7).count()

    labels, new_users = _daily_series(User.objects.all(), "created_at", 14)
    _, athlete_revenue = _daily_series(subs_q, "verified_at", 14, value="amount")
    _, coach_revenue = _daily_series(coach_payments, "verified_at", 14, value="amount")
    revenue = [a + b for a, b in zip(athlete_revenue, coach_revenue)]
    _, tokens = _daily_series(GymToken.objects.all(), "issued_at", 14)

    month_start = jdatetime.date.fromgregorian(date=today).replace(day=1).togregorian()
    top = list(
        visits.filter(settlement_at__date__gte=month_start)
        .values("gym_id", "gym__name").annotate(n=Count("id")).order_by("-n")[:5]
    )
    top_max = max([t["n"] for t in top], default=1)
    for t in top:
        t["pct"] = round(t["n"] * 100 / top_max)

    ctx = {
        "stats": {
            "users": User.objects.count(),
            "users_active": User.objects.filter(is_active=True).count(),
            "owners": memberships.filter(role="owner").values("user_id").distinct().count(),
            "gym_staff": memberships.exclude(role="owner").values("user_id").distinct().count(),
            "coaches": directory_queryset(User.objects.all()).filter(directory_rule("coach")).count(),
            "admins": User.objects.filter(Q(is_staff=True) | Q(is_superuser=True), is_active=True).count(),
            "visits_today": visits.filter(settlement_at__date=today).count(),
            "visits_7": visits.filter(settlement_at__gte=d7).count(),
            "support_open": SupportTicket.objects.filter(status="open").count(),
            "gym_balance": sum(max(0, v) for v in outstanding.values()),
            "gym_balance_count": sum(v > 0 for v in outstanding.values()),
            "gyms": Gym.objects.count(),
            "gyms_open": Gym.objects.filter(is_open=True).count(),
            "plans": Plan.objects.count(),
            "subs_active": UserSubscription.objects.filter(
                status="active", end_date__gt=now).count(),
            "tickets_pending": GymChangeRequest.objects.filter(status="pending").count(),
            "tokens_today": GymToken.objects.filter(
                issued_at__date=timezone.localdate()).count(),
            "users_7": users_7, "rev_7": rev_7, "athlete_rev_7": athlete_rev_7, "coach_rev_7": coach_rev_7, "tok_7": tok_7,
        },
        "deltas": {
            "users": _delta(users_7, users_p7),
            "revenue": _delta(rev_7, rev_p7),
            "tokens": _delta(tok_7, tok_p7),
        },
        "chart": {"labels": labels, "users": new_users, "revenue": revenue, "tokens": tokens},
        "top_gyms": top,
        "recent_tickets": GymChangeRequest.objects.select_related("gym", "requested_by").order_by("-created_at", "-pk")[:6],
        "recent_users": User.objects.order_by("-created_at")[:6],
        "recent_subs": UserSubscription.objects.select_related("user", "plan").order_by("-created_at", "-pk")[:6],
    }
    return render(request, "platform_admin/dashboard.html", ctx)


@platform_staff_required
def users_list(request):
    q = request.GET.get("q", "").strip()
    from .user_roles import directory_queryset, directory_rule, TABS
    qs = directory_queryset(User.objects.all()).order_by("-created_at", "-pk")
    tabs = []
    for key,label,icon in TABS:
        params=request.GET.copy()
        params.pop("page",None)
        if key: params["role"]=key
        else: params.pop("role", None)
        tabs.append({"key":key,"label":label,"icon":icon,"query":params.urlencode(),
                     "count":qs.filter(directory_rule(key)).count() if key else qs.count(),
                     "selected":request.GET.get("role","")==key})
    return render(request,"platform_admin/users_list.html", {
        "page_obj": _paginate(request, qs), "q":q,"role_tabs":tabs,
    })


@platform_staff_required
@require_http_methods(["GET", "POST"])
def user_detail(request, pk):
    user_obj = get_object_or_404(User, pk=pk)
    can_manage_user = may_manage_platform_account(request.user,user_obj)
    from .user_roles import MembershipForm, eligible, scoped_operation_status
    from django.core.exceptions import ValidationError
    from gym_panel.permissions import effective_permission_codes
    from gym_panel.models import StaffPermission
    assignment = request.method == "POST" and request.POST.get("action") == "assign_gym"
    form = SafeUserEditForm(request.POST if request.method == "POST" and not assignment else None,
                            request.FILES if request.method == "POST" and not assignment else None, instance=user_obj, actor=request.user)
    membership_form = None
    selected_gym = None
    gym_id = request.POST.get("gym_id","") if assignment else request.GET.get("gym_id","")
    eligible_for_gym = eligible(user_obj) and can_manage_user
    if eligible_for_gym and gym_id.isascii() and gym_id.isdigit() and len(gym_id)<=10:
        selected_gym = Gym.objects.filter(pk=int(gym_id)).first()
        if selected_gym:
            existing = user_obj.gym_accesses.filter(gym=selected_gym).first()
            if existing:
                return redirect("platform_admin:gym_staff_edit",pk=existing.pk)
            membership_form=MembershipForm(request.POST if assignment else None,gym=selected_gym)
    if assignment:
        if not membership_form:
            messages.error(request,"حساب یا باشگاه برای اتصال مجاز نیست.")
        elif membership_form.is_valid():
            try:
                membership_form.save(user_obj,request.user)
            except ValidationError as exc:
                membership_form.add_error(None,exc)
            else:
                messages.success(request,"دسترسی باشگاه ایجاد شد.")
                return redirect("platform_admin:user_detail",pk=pk)
    if request.method == "POST" and not assignment and form.is_valid():
        with transaction.atomic():
            if user_obj.is_superuser and not form.cleaned_data.get("is_active") and not User.objects.select_for_update().filter(is_superuser=True,is_active=True).exclude(pk=user_obj.pk).exists():
                form.add_error("is_active","آخرین مدیر کل فعال قابل غیرفعال‌کردن نیست.")
            else:
                form.save()
                messages.success(request, "کاربر به‌روزرسانی شد.")
                return redirect("platform_admin:user_detail", pk=pk)
    subs = user_obj.subscriptions.select_related("plan").order_by("-created_at")[:20]
    grants = list(user_obj.gym_accesses.select_related("gym").prefetch_related("sport_units__sport","permissions").order_by("gym__name"))
    for grant in grants:
        codes=effective_permission_codes(grant)
        grant.permission_labels=[label for code,label in StaffPermission.CODE_CHOICES if code in codes]
        day=timezone.localdate()
        grant.currently_active = bool(grant.is_active and user_obj.is_active and user_obj.is_staff_user
            and (not grant.start_date or grant.start_date<=day) and (not grant.end_date or grant.end_date>=day))
        grant.scoped_status=scoped_operation_status(grant) if grant.gym.sport_units_enabled and grant.role!="owner" else []
    return render(request,"platform_admin/user_detail.html", {
        "obj":user_obj,"form":form,"subs":subs,"can_manage_user":can_manage_user,
        "grants":grants,"coaches":user_obj.coach_profiles.select_related("gym"),
        "eligible_for_gym":eligible_for_gym,"gym_options":Gym.objects.order_by("name","pk") if eligible_for_gym else [],
        "selected_gym":selected_gym,"membership_form":membership_form,
    })


@platform_staff_required
def gyms_list(request):
    q = request.GET.get("q", "").strip()[:200]
    gender = request.GET.get("gender", "")
    status = request.GET.get("status", "")
    popular = request.GET.get("popular", "")
    sport = request.GET.get("sport", "")
    qs = Gym.objects.annotate(
        staff_count=Count("staff_accesses", distinct=True),
        sport_count=Count("sports", distinct=True),
        priced_sport_count=Count("prices__sport", distinct=True),
    ).order_by("name", "pk")
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(address__icontains=q) | Q(phone__icontains=q) | Q(phone_secondary__icontains=q))
    if gender in {"men","women","both"}:
        qs = qs.filter(gender=gender)
    if status in {"open","closed"}:
        qs = qs.filter(is_open=status=="open")
    if popular in {"yes","no"}:
        qs = qs.filter(is_popular=popular=="yes")
    if sport.isascii() and sport.isdigit() and len(sport)<=10:
        qs = qs.filter(sports__id=int(sport))
    return render(request,"platform_admin/gyms_list.html", {
        "page_obj":_paginate(request,qs), "q":q, "gender":gender,
        "status":status, "popular":popular, "sport":sport,
        "sports":Sport.objects.order_by("name"),
    })


def _save_gym_editor(form, sets):
    from django.core.exceptions import ValidationError
    from django.db import IntegrityError
    from gym.models import GymBanner
    from .gym_admin_forms import save_related

    original_cover = ""
    if form.instance.pk:
        original_cover = Gym.objects.filter(pk=form.instance.pk).values_list("cover_image",flat=True).first() or ""
    originals = dict(GymBanner.objects.filter(gym_id=form.instance.pk).values_list("pk","image")) if form.instance.pk else {}
    gallery_rows = []
    try:
        with transaction.atomic():
            gym = form.save()
            count = _save_gallery(form,gym,gallery_rows)
            save_related(gym,sets)
        return gym,count
    except Exception as exc:
        # Storage writes occur outside the DB transaction. Remove only newly
        # written, now-unreferenced files; never remove existing media.
        fields = []
        if "cover_image" in form.files:
            fields.append((form.instance.cover_image,original_cover))
        fields.extend((row.image,"") for row in gallery_rows)
        for row in sets["banners"].forms:
            if row.add_prefix("image") in row.files:
                fields.append((row.instance.image,originals.get(row.instance.pk,"")))
        for f, old in fields:
            name = getattr(f,"name",None)
            if name and name!=old and getattr(f,"_committed",False):
                if not (Gym.objects.filter(cover_image=name).exists() or GymImage.objects.filter(image=name).exists()
                        or GymBanner.objects.filter(image=name).exists()):
                    try:
                        f.storage.delete(name)
                    except OSError:
                        pass
        if isinstance(exc,ValidationError):
            form.add_error(None,exc)
        elif isinstance(exc,(IntegrityError,OSError)):
            form.add_error(None,"ذخیره انجام نشد؛ اطلاعات یا فایل تغییر کرده است. دوباره تلاش کنید.")
        else:
            raise
        return None,0


def _gym_editor_context(form, sets, gym=None):
    if gym is None:
        return {"form":form,"title":"افزودن باشگاه","gym":None,"images":[],"peaks":[],"staff":[],"day_schedules":[],**sets}
    return {
        "form":form,"title":f"ویرایش باشگاه: {gym.name}","gym":gym,
        "staff":gym.staff_accesses.select_related("user").order_by("-created_at")[:50],
        "images":list(gym.images.all()), "peaks":gym.peak_windows.filter(weekday__isnull=False),
        "day_schedules":gym.day_schedules.order_by("weekday","gender"), **sets,
    }


@platform_staff_required
@require_http_methods(["GET","POST"])
def gym_create(request):
    from .gym_admin_forms import editor_formsets, validate_related
    form = GymForm(request.POST if request.method=="POST" else None,request.FILES if request.method=="POST" else None)
    sets = editor_formsets(request,form)
    if request.method=="POST" and validate_related(form,sets):
        gym,count = _save_gym_editor(form,sets)
        if gym:
            message = f"باشگاه «{gym.name}» ایجاد شد."
            if count:
                message += f" ({count} عکس آلبوم)"
            if form.cleaned_data.get("staff_phone"):
                message += " کارمند نیز ثبت شد."
            messages.success(request,message)
            return redirect("platform_admin:gym_detail",pk=gym.pk)
    return render(request,"platform_admin/gym_form.html",_gym_editor_context(form,sets))


@platform_staff_required
@require_http_methods(["GET","POST"])
def gym_detail(request,pk):
    from .gym_admin_forms import editor_formsets, validate_related
    # Acquire the gym row lock before reading its current fields and related rows.
    # This serializes changes through this editor, including general windows.
    with transaction.atomic():
        qs = Gym.objects.select_for_update() if request.method=="POST" else Gym.objects.all()
        gym = get_object_or_404(qs,pk=pk)
        form = GymForm(request.POST if request.method=="POST" else None,request.FILES if request.method=="POST" else None,instance=gym)
        sets = editor_formsets(request,form)
        if request.method=="POST" and validate_related(form,sets):
            updated,count = _save_gym_editor(form,sets)
            if updated:
                message = "باشگاه ذخیره شد."
                if count:
                    message += f" ({count} عکس جدید به آلبوم اضافه شد)"
                if form.cleaned_data.get("staff_phone"):
                    message += " کارمند ثبت/به‌روز شد."
                messages.success(request,message)
                return redirect("platform_admin:gym_detail",pk=pk)
        return render(request,"platform_admin/gym_form.html",_gym_editor_context(form,sets,gym))


@platform_staff_required
@require_POST
def gym_delete(request, pk):
    with transaction.atomic():
        gym = get_object_or_404(Gym.objects.select_for_update(), pk=pk)
        name = gym.name
        if any(manager.exists() for manager in (gym.payouts,gym.weekly_settlements,gym.visits,gym.tokens,gym.customers,gym.change_requests,gym.staff_accesses,gym.reviews,gym.coaches,gym.plans)):
            messages.error(request, "باشگاه دارای سابقه پرداخت، مراجعه، بلیت یا مشتری قابل حذف نیست.")
            return redirect("platform_admin:gym_account", pk=pk)
        gym.delete()
    messages.warning(request, f"باشگاه «{name}» حذف شد.")
    return redirect("platform_admin:gyms_list")


@platform_staff_required
@require_POST
def gym_toggle_open(request, pk):
    gym = get_object_or_404(Gym, pk=pk)
    gym.is_open = not gym.is_open
    gym.save(update_fields=["is_open"])
    messages.success(request, f"وضعیت باز/بسته «{gym.name}» تغییر کرد.")
    return redirect("platform_admin:gyms_list")


@platform_staff_required
@require_POST
def gym_image_delete(request, pk):
    img = get_object_or_404(GymImage, pk=pk)
    gym_id = img.gym_id
    img.delete()
    messages.warning(request, "عکس از آلبوم حذف شد.")
    return redirect("platform_admin:gym_detail", pk=gym_id)


@platform_staff_required
@require_POST
def gym_peak_delete(request, pk):
    win = get_object_or_404(GymPeakWindow, pk=pk)
    gym_id = win.gym_id
    win.delete()
    messages.warning(request, "بازه peak حذف شد.")
    return redirect("platform_admin:gym_detail", pk=gym_id)


@platform_staff_required
@require_POST
def gym_staff_delete(request, pk):
    with transaction.atomic():
        original = get_object_or_404(GymStaffAccess.objects.select_related("user"), pk=pk)
        gym_id = original.gym_id
        Gym.objects.select_for_update().get(pk=gym_id)
        access = get_object_or_404(GymStaffAccess.objects.select_for_update().select_related("user"), pk=pk)
        if not may_manage_platform_account(request.user,access.user):
            messages.error(request,"فقط مدیر کل می‌تواند دسترسی این حساب را تغییر دهد.")
            return redirect("platform_admin:gym_detail",pk=gym_id)
        access.is_active = False
        access.save(update_fields=["is_active"])
    messages.warning(request, "دسترسی کارمند غیرفعال شد؛ سابقه آن حفظ شده است.")
    return redirect("platform_admin:gym_detail", pk=gym_id)


@platform_staff_required
def plans_list(request):
    qs = Plan.objects.annotate(sub_count=Count("subscriptions")).order_by("order", "price")
    page = _paginate(request, qs)
    return render(request, "platform_admin/plans_list.html", {"plans": page, "page_obj": page})


@platform_staff_required
@require_http_methods(["GET", "POST"])
def plan_create(request):
    form = PlanForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        plan = form.save()
        messages.success(request, f"پلن «{plan.name}» ایجاد شد.")
        return redirect("platform_admin:plans_list")
    return render(request, "platform_admin/plan_form.html", {"form": form, "title": "افزودن پلن"})


@platform_staff_required
@require_http_methods(["GET", "POST"])
def plan_edit(request, pk):
    plan = get_object_or_404(Plan, pk=pk)
    form = PlanForm(request.POST or None, instance=plan)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "پلن ذخیره شد.")
        return redirect("platform_admin:plans_list")
    return render(
        request,
        "platform_admin/plan_form.html",
        {"form": form, "title": f"ویرایش پلن: {plan.name}", "plan": plan},
    )


@platform_staff_required
@require_POST
def plan_delete(request, pk):
    with transaction.atomic():
        plan = get_object_or_404(Plan.objects.select_for_update(), pk=pk)
        if plan.subscriptions.exists() or plan.payments.exists():
            messages.error(request, "این پلن سابقه اشتراک یا پرداخت دارد و قابل حذف نیست.")
            return redirect("platform_admin:plan_edit", pk=pk)
        name = plan.name
        plan.delete()
    messages.warning(request, f"پلن «{name}» حذف شد.")
    return redirect("platform_admin:plans_list")

@platform_staff_required
def subscriptions_list(request):
    status = request.GET.get("status", "")
    q = request.GET.get("q", "").strip()
    qs = UserSubscription.objects.select_related("user", "plan").order_by("-created_at")
    return render(
        request,
        "platform_admin/subscriptions_list.html",
        {"page_obj": _paginate(request, qs), "status": status, "q": q},
    )


@platform_staff_required
@require_POST
def subscription_cancel(request, pk):
    sub = get_object_or_404(UserSubscription, pk=pk)
    if sub.status == "active":
        sub.status = "cancelled"
        sub.save(update_fields=["status"])
        from realtime.events import publish_subscription_changed

        publish_subscription_changed(sub.user_id, reason="cancelled")
        messages.warning(request, "اشتراک لغو شد.")
    else:
        messages.info(request, "این اشتراک فعال نیست.")
    return redirect("platform_admin:subscriptions_list")


@platform_staff_required
def tickets_list(request):
    status = request.GET.get("status", "pending")
    qs = GymChangeRequest.objects.select_related("gym", "requested_by").order_by("-created_at")
    return render(
        request,
        "platform_admin/tickets_list.html",
        {"page_obj": _paginate(request, qs), "status": status},
    )


TICKET_EDITABLE_FIELDS = {"name", "address", "latitude", "longitude"}


def _apply_ticket(cr):
    if cr.request_type == "field_edit":
        for field, value in (cr.payload or {}).items():
            if field in TICKET_EDITABLE_FIELDS:
                setattr(cr.gym, field, value)
        cr.gym.save()
    elif cr.request_type == "new_sport":
        payload = cr.payload or {}
        name = payload.get("name")
        category_id = payload.get("category_id")
        if name and category_id:
            sport = Sport.objects.create(name=name, category_id=category_id)
            cr.gym.sports.add(sport)


@platform_staff_required
@require_http_methods(["GET", "POST"])
def ticket_detail(request, pk):
    ticket = get_object_or_404(
        GymChangeRequest.objects.select_related("gym", "requested_by"), pk=pk
    )
    form = TicketReviewForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        action = request.POST.get("action")
        note = form.cleaned_data.get("admin_note") or ""
        msg = form.cleaned_data.get("message") or ""
        if action == "approve" and ticket.status == "pending":
            _apply_ticket(ticket)
            ticket.status = "approved"
            ticket.admin_note = note
            ticket.reviewed_at = timezone.now()
            ticket.save()
            GymTicketMessage.objects.create(
                ticket=ticket,
                sender_role="admin",
                sender=request.user,
                message=msg or "تیکت تایید و اعمال شد.",
            )
            messages.success(request, "تیکت تایید شد.")
        elif action == "reject" and ticket.status == "pending":
            ticket.status = "rejected"
            ticket.admin_note = note
            ticket.reviewed_at = timezone.now()
            ticket.save()
            GymTicketMessage.objects.create(
                ticket=ticket,
                sender_role="admin",
                sender=request.user,
                message=msg or f"تیکت رد شد. {note}".strip(),
            )
            messages.warning(request, "تیکت رد شد.")
        elif action == "reply" and msg:
            GymTicketMessage.objects.create(
                ticket=ticket,
                sender_role="admin",
                sender=request.user,
                message=msg,
            )
            messages.success(request, "پیام ارسال شد.")
        return redirect("platform_admin:ticket_detail", pk=pk)

    msgs = ticket.messages.select_related("sender").order_by("created_at")
    return render(
        request,
        "platform_admin/ticket_detail.html",
        {"ticket": ticket, "form": form, "msgs": msgs},
    )


@platform_staff_required
@require_POST
def gym_day_delete(request, pk):
    item = get_object_or_404(GymDayHours, pk=pk)
    gym_pk = item.gym_id
    item.delete()
    messages.success(request, "ساعت ویژه حذف شد.")
    return redirect("platform_admin:gym_detail", pk=gym_pk)


@platform_staff_required
@require_http_methods(["GET", "POST"])
def gym_staff_edit(request, pk):
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
    from .user_roles import MembershipForm, eligible
    from gym_panel.permissions import inherits_role_defaults

    access = get_object_or_404(GymStaffAccess.objects.select_related("user", "gym"), pk=pk)
    if not may_manage_platform_account(request.user,access.user) or not eligible(access.user):
        messages.error(request,"این حساب برای تغییر نقش باشگاه مجاز نیست.")
        return redirect("platform_admin:gym_detail",pk=access.gym_id)
    data = request.POST.copy() if request.method == "POST" else None
    metadata = GymStaffEditForm(data, initial={"full_name":access.user.full_name,
                            "role":access.role,"is_active":access.is_active})
    # Similarly to the old form, legacy callers can submit role/title without
    # editing existing granular permissions. The new form always sends a
    # marker, including when deliberately removing all permissions or units.
    if data is not None and not data.get("membership_fields"):
        data["use_role_defaults"]="default" if inherits_role_defaults(access) or access.role=="owner" else "custom"
        if data.get("role")!="owner":
            data.setlist("permissions",list(access.permissions.values_list("code",flat=True)))
            data.setlist("sport_units",list(access.sport_units.values_list("pk",flat=True)))
    form = MembershipForm(data,gym=access.gym,access=access)
    if request.method == "POST":
        membership_valid, metadata_valid = form.is_valid(), metadata.is_valid()
        if metadata_valid:
            password=metadata.cleaned_data["password"]
            if password:
                try: validate_password(password,access.user)
                except ValidationError as exc: metadata.add_error("password",exc)
        if membership_valid and metadata_valid and not metadata.errors:
            try:
                with transaction.atomic():
                    access = form.save(access.user,request.user)
                    user=access.user
                    user.full_name=metadata.cleaned_data["full_name"]
                    if password: user.set_password(password)
                    user.save(update_fields=["full_name"]+(["password"] if password else []))
                    if password:
                        for token in OutstandingToken.objects.filter(user=user):
                            BlacklistedToken.objects.get_or_create(token=token)
                messages.success(request,"اطلاعات و دسترسی کارمند ذخیره شد.")
                return redirect("platform_admin:gym_detail",pk=access.gym_id)
            except ValidationError as exc:
                form.add_error(None,exc)
    return render(request,"platform_admin/gym_staff_edit.html",{"form":form,"metadata":metadata,"access":access})
