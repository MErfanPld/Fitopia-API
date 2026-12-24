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
from .forms import GymForm, GymStaffEditForm, LoginForm, PlanForm, TicketReviewForm, UserEditForm

User = get_user_model()


def _paginate(request, qs, per_page=20):
    paginator = Paginator(qs, per_page)
    return paginator.get_page(request.GET.get("page"))


def _save_gallery(request, gym):
    files = request.FILES.getlist("gallery_images")
    count = 0
    for f in files:
        if f:
            GymImage.objects.create(gym=gym, image=f)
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
        return {"pct": None, "dir": "up" if cur > 0 else "flat"}
    pct = round((cur - prev) * 100 / prev)
    return {"pct": abs(pct), "dir": "up" if pct > 0 else ("down" if pct < 0 else "flat")}


@platform_staff_required
def dashboard(request):
    from django.db.models import Count, Sum
    from gym_panel.models import GymVisit

    now = timezone.now()
    d7, d14 = now - timezone.timedelta(days=7), now - timezone.timedelta(days=14)
    users_7 = User.objects.filter(created_at__gte=d7).count()
    users_p7 = User.objects.filter(created_at__gte=d14, created_at__lt=d7).count()
    subs_q = UserSubscription.objects.exclude(status="cancelled")
    rev_7 = subs_q.filter(created_at__gte=d7).aggregate(s=Sum("paid_amount"))["s"] or 0
    rev_p7 = subs_q.filter(created_at__gte=d14, created_at__lt=d7).aggregate(s=Sum("paid_amount"))["s"] or 0
    tok_7 = GymToken.objects.filter(issued_at__gte=d7).count()
    tok_p7 = GymToken.objects.filter(issued_at__gte=d14, issued_at__lt=d7).count()

    labels, new_users = _daily_series(User.objects.all(), "created_at", 14)
    _, revenue = _daily_series(subs_q, "created_at", 14, value="paid_amount")
    _, tokens = _daily_series(GymToken.objects.all(), "issued_at", 14)

    month_start = timezone.localdate().replace(day=1)
    top = list(
        GymVisit.objects.filter(source="token", created_at__date__gte=month_start)
        .values("gym_id", "gym__name").annotate(n=Count("id")).order_by("-n")[:5]
    )
    top_max = max([t["n"] for t in top], default=1)
    for t in top:
        t["pct"] = round(t["n"] * 100 / top_max)

    ctx = {
        "stats": {
            "users": User.objects.count(),
            "users_active": User.objects.filter(is_active=True).count(),
            "gyms": Gym.objects.count(),
            "gyms_open": Gym.objects.filter(is_open=True).count(),
            "plans": Plan.objects.count(),
            "subs_active": UserSubscription.objects.filter(
                status="active", end_date__gt=now).count(),
            "tickets_pending": GymChangeRequest.objects.filter(status="pending").count(),
            "tokens_today": GymToken.objects.filter(
                issued_at__date=timezone.localdate()).count(),
            "users_7": users_7, "rev_7": rev_7, "tok_7": tok_7,
        },
        "deltas": {
            "users": _delta(users_7, users_p7),
            "revenue": _delta(rev_7, rev_p7),
            "tokens": _delta(tok_7, tok_p7),
        },
        "chart": {"labels": labels, "users": new_users, "revenue": revenue, "tokens": tokens},
        "top_gyms": top,
        "recent_tickets": GymChangeRequest.objects.select_related("gym", "requested_by")[:6],
        "recent_users": User.objects.order_by("-created_at")[:6],
        "recent_subs": UserSubscription.objects.select_related("user", "plan")[:6],
    }
    return render(request, "platform_admin/dashboard.html", ctx)


@platform_staff_required
def users_list(request):
    q = request.GET.get("q", "").strip()
    qs = User.objects.all().order_by("-created_at")
    if q:
        qs = qs.filter(
            Q(full_name__icontains=q)
            | Q(phone_number__icontains=q)
            | Q(username__icontains=q)
        )
    return render(
        request,
        "platform_admin/users_list.html",
        {"page_obj": _paginate(request, qs), "q": q},
    )


@platform_staff_required
@require_http_methods(["GET", "POST"])
def user_detail(request, pk):
    user_obj = get_object_or_404(User, pk=pk)
    if (
        request.method == "POST"
        and user_obj.is_superuser
        and not request.user.is_superuser
    ):
        messages.error(request, "اجازه ویرایش سوپریوزر را ندارید.")
        return redirect("platform_admin:user_detail", pk=pk)
    form = UserEditForm(request.POST or None, instance=user_obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "کاربر به‌روزرسانی شد.")
        return redirect("platform_admin:user_detail", pk=pk)
    subs = user_obj.subscriptions.select_related("plan").order_by("-created_at")[:20]
    return render(
        request,
        "platform_admin/user_detail.html",
        {"obj": user_obj, "form": form, "subs": subs},
    )


@platform_staff_required
def gyms_list(request):
    q = request.GET.get("q", "").strip()
    qs = Gym.objects.annotate(staff_count=Count("staff_accesses")).order_by("name")
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(address__icontains=q) | Q(phone__icontains=q))
    return render(
        request,
        "platform_admin/gyms_list.html",
        {"page_obj": _paginate(request, qs), "q": q},
    )


@platform_staff_required
@require_http_methods(["GET", "POST"])
def gym_create(request):
    form = GymForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            gym = form.save()
            n = _save_gallery(request, gym)
        msg = f"باشگاه «{gym.name}» ایجاد شد."
        if n:
            msg += f" ({n} عکس آلبوم)"
        if form.cleaned_data.get("staff_phone"):
            msg += " کارمند نیز ثبت شد."
        messages.success(request, msg)
        return redirect("platform_admin:gym_detail", pk=gym.pk)
    return render(
        request,
        "platform_admin/gym_form.html",
        {"form": form, "title": "افزودن باشگاه", "gym": None, "images": [], "peaks": [], "staff": []},
    )


@platform_staff_required
@require_http_methods(["GET", "POST"])
def gym_detail(request, pk):
    gym = get_object_or_404(Gym, pk=pk)
    form = GymForm(request.POST or None, request.FILES or None, instance=gym)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            form.save()
            n = _save_gallery(request, gym)
        msg = "باشگاه ذخیره شد."
        if n:
            msg += f" ({n} عکس جدید به آلبوم اضافه شد)"
        if form.cleaned_data.get("staff_phone"):
            msg += " کارمند ثبت/به‌روز شد."
        messages.success(request, msg)
        return redirect("platform_admin:gym_detail", pk=pk)
    staff = gym.staff_accesses.select_related("user").order_by("-created_at")[:50]
    images = list(gym.images.all())
    peaks = gym.peak_windows.filter(weekday__isnull=False)
    return render(
        request,
        "platform_admin/gym_form.html",
        {
            "form": form,
            "title": f"ویرایش باشگاه: {gym.name}",
            "gym": gym,
            "staff": staff,
            "images": images,
            "peaks": peaks,
            "day_schedules": gym.day_schedules.order_by("weekday", "gender"),
        },
    )


@platform_staff_required
@require_POST
def gym_delete(request, pk):
    gym = get_object_or_404(Gym, pk=pk)
    name = gym.name
    if gym.payouts.exists():
        messages.error(request, "باشگاه دارای سابقه پرداخت قابل حذف نیست.")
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
    access = get_object_or_404(GymStaffAccess, pk=pk)
    gym_id = access.gym_id
    access.delete()
    messages.warning(request, "دسترسی کارمند از باشگاه حذف شد.")
    return redirect("platform_admin:gym_detail", pk=gym_id)


@platform_staff_required
def plans_list(request):
    qs = Plan.objects.annotate(sub_count=Count("subscriptions")).order_by("order", "price")
    return render(request, "platform_admin/plans_list.html", {"plans": qs})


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
    plan = get_object_or_404(Plan, pk=pk)
    if plan.subscriptions.exists():
        messages.error(request, "این پلن اشتراک دارد و قابل حذف نیست.")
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
    if status in {"active", "expired", "cancelled"}:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(
            Q(user__full_name__icontains=q)
            | Q(user__phone_number__icontains=q)
            | Q(plan__name__icontains=q)
        )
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
    if status in {"pending", "approved", "rejected"}:
        qs = qs.filter(status=status)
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
    access = get_object_or_404(GymStaffAccess.objects.select_related("user", "gym"), pk=pk)
    form = GymStaffEditForm(request.POST or None, initial={
        "full_name": access.user.full_name, "role": access.role, "is_active": access.is_active,
    })
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = access.user
            user.full_name = form.cleaned_data["full_name"]
            if form.cleaned_data["password"]:
                user.set_password(form.cleaned_data["password"])
            user.save()
            access.role = form.cleaned_data["role"]
            access.is_active = form.cleaned_data["is_active"]
            access.save(update_fields=["role", "is_active"])
        messages.success(request, "اطلاعات و دسترسی کارمند ذخیره شد.")
        return redirect("platform_admin:gym_detail", pk=access.gym_id)
    return render(request, "platform_admin/gym_staff_edit.html", {"form": form, "access": access})
