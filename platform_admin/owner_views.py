"""امکانات مدیریتی صاحبان پلتفرم: اسلایدر، نظرات، گزارش مالی، اشتراک دستی، رمز کاربر."""
import csv
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from .jalali import panel_date
from django.views.decorators.http import require_http_methods, require_POST

from core.models import HomeSlider
from gym.models import Gym, GymReview
from gym_panel.models import GymVisit
from subscriptions.models import UserSubscription
from tokens.models import GymToken

from .decorators import platform_staff_required
from .forms import GrantSubscriptionForm, HomeSliderForm, SetPasswordForm
from .views import _paginate
from .user_security import may_manage_platform_account

User = get_user_model()


# ── اسلایدر صفحه اصلی ──────────────────────────────────────
@platform_staff_required
def sliders_list(request):
    return render(request, "platform_admin/sliders_list.html",
                  {"items": HomeSlider.objects.all()})


@platform_staff_required
@require_http_methods(["GET", "POST"])
def slider_create(request):
    form = HomeSliderForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "اسلایدر اضافه شد.")
        return redirect("platform_admin:sliders_list")
    return render(request, "platform_admin/generic_form.html", {
        "form": form, "title": "افزودن اسلایدر", "back_url": "platform_admin:sliders_list"})


@platform_staff_required
@require_http_methods(["GET", "POST"])
def slider_edit(request, pk):
    obj = get_object_or_404(HomeSlider, pk=pk)
    form = HomeSliderForm(request.POST or None, request.FILES or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "اسلایدر ذخیره شد.")
        return redirect("platform_admin:sliders_list")
    return render(request, "platform_admin/generic_form.html", {
        "form": form, "title": f"ویرایش: {obj.title}", "back_url": "platform_admin:sliders_list",
        "delete_url": "platform_admin:slider_delete", "delete_pk": pk})


@platform_staff_required
@require_POST
def slider_delete(request, pk):
    get_object_or_404(HomeSlider, pk=pk).delete()
    messages.warning(request, "اسلایدر حذف شد.")
    return redirect("platform_admin:sliders_list")


# ── نظرات کاربران ──────────────────────────────────────────
@platform_staff_required
def reviews_list(request):
    q = request.GET.get("q", "").strip()
    qs = GymReview.objects.select_related("gym").order_by("-created_at")
    if q:
        qs = qs.filter(Q(comment__icontains=q) | Q(name__icontains=q) | Q(gym__name__icontains=q))
    return render(request, "platform_admin/reviews_list.html",
                  {"page_obj": _paginate(request, qs), "q": q})


@platform_staff_required
@require_POST
def review_delete(request, pk):
    get_object_or_404(GymReview, pk=pk).delete()
    messages.warning(request, "نظر حذف شد.")
    return redirect("platform_admin:reviews_list")


# ── اشتراک دستی / انقضا ────────────────────────────────────
@platform_staff_required
@require_http_methods(["GET", "POST"])
def subscription_grant(request):
    form = GrantSubscriptionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        sub = UserSubscription(
            user=form.user, plan=form.cleaned_data["plan"],
            paid_amount=form.cleaned_data["paid_amount"], status="active",
        )
        sub.save()
        from realtime.events import publish_subscription_changed

        publish_subscription_changed(sub.user_id, reason="admin_grant")
        messages.success(request, f"اشتراک «{sub.plan.name}» برای {form.user} ثبت شد.")
        return redirect("platform_admin:user_detail", pk=form.user.pk)
    return render(request, "platform_admin/generic_form.html", {
        "form": form, "title": "ثبت اشتراک دستی برای کاربر",
        "back_url": "platform_admin:subscriptions_list"})


@platform_staff_required
@require_POST
def subscription_expire(request, pk):
    sub = get_object_or_404(UserSubscription, pk=pk)
    if sub.status == "active":
        sub.expire()
        messages.warning(request, "اشتراک منقضی شد و توکن‌های باقیمانده به تخفیف تبدیل شد.")
    else:
        messages.info(request, "این اشتراک فعال نیست.")
    return redirect("platform_admin:subscriptions_list")


# ── رمز کاربر ──────────────────────────────────────────────
@platform_staff_required
@require_POST
def user_set_password(request, pk):
    from rest_framework_simplejwt.token_blacklist.models import (
        BlacklistedToken, OutstandingToken)
    user = get_object_or_404(User, pk=pk)
    if not may_manage_platform_account(request.user,user):
        messages.error(request, "فقط مدیر کل می‌تواند رمز ادمین‌های پلتفرم را تغییر دهد.")
        return redirect("platform_admin:user_detail", pk=pk)
    form = SetPasswordForm(request.POST, user=user)
    if form.is_valid():
        user.set_password(form.cleaned_data["new_password"])
        user.save(update_fields=["password"])
        for t in OutstandingToken.objects.filter(user=user):
            BlacklistedToken.objects.get_or_create(token=t)
        messages.success(request, "رمز تغییر کرد و توکن‌های تمدید قبلی باطل شدند. توکن دسترسی قبلی تا پایان اعتبار کوتاه خود معتبر است.")
    else:
        for errs in form.errors.values():
            for e in errs:
                messages.error(request, e)
    return redirect("platform_admin:user_detail", pk=pk)


# ── گزارش مالی و تسویه ─────────────────────────────────────
def _date_param(request, name):
    try:
        return panel_date(request.GET.get(name, ""))
    except ValueError:
        return None


def _csv_safe(v):
    s = str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


@platform_staff_required
def reports(request):
    today = timezone.localdate()
    d_to = _date_param(request, "to") or today
    d_from = _date_param(request, "from") or (d_to - timedelta(days=29))
    if d_from > d_to:
        d_from, d_to = d_to, d_from

    subs = UserSubscription.objects.filter(
        created_at__date__gte=d_from, created_at__date__lte=d_to
    ).exclude(status="cancelled")
    revenue = subs.aggregate(s=Sum("paid_amount"), n=Count("id"))
    visits = GymVisit.objects.filter(
        source="token", created_at__date__gte=d_from, created_at__date__lte=d_to
    )
    per_gym = list(
        visits.values("gym_id", "gym__name")
        .annotate(visits=Count("id"), payable=Sum("price"))
        .order_by("-payable")
    )
    payable_total = sum(r["payable"] or 0 for r in per_gym)
    rev = revenue["s"] or 0

    if request.GET.get("format") == "csv":
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="settlement_{d_from}_{d_to}.csv"'
        resp.write("﻿")
        w = csv.writer(resp)
        w.writerow(["gym_id", "gym", "visits", "payable_toman"])
        for r in per_gym:
            w.writerow([r["gym_id"], _csv_safe(r["gym__name"]), r["visits"], r["payable"] or 0])
        return resp

    ctx = {
        "d_from": d_from, "d_to": d_to,
        "revenue": rev, "subs_count": revenue["n"] or 0,
        "new_users": User.objects.filter(
            created_at__date__gte=d_from, created_at__date__lte=d_to).count(),
        "tokens_issued": GymToken.objects.filter(
            issued_at__date__gte=d_from, issued_at__date__lte=d_to).count(),
        "tokens_used": GymToken.objects.filter(
            used_at__date__gte=d_from, used_at__date__lte=d_to, status="used").count(),
        "per_gym": per_gym, "payable_total": payable_total,
        "margin": rev - payable_total,
        "active_subs": UserSubscription.objects.filter(
            status="active", end_date__gt=timezone.now()).count(),
    }
    return render(request, "platform_admin/reports.html", ctx)
