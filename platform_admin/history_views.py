"""Read-only, allowlisted inspection of financial and operational records."""
from django.shortcuts import render, get_object_or_404
from django.http import Http404
from django.urls import reverse
from django.views.decorators.http import require_GET
from .decorators import platform_staff_required
from gym.settlements import confirmed_breakdown
from .collection_tools import SPECS
from .jalali import jalali
from .views import _paginate

def date(value):
    return jalali(value,"%Y/%m/%d %H:%M") if value else "—"

def amount(value):
    return f"{value:,}" if value is not None else "—"

HISTORY={
 "payments":("تراکنش‌های ورزشکاران",("شناسه","کاربر","پلن","مبلغ (تومان)","وضعیت","تاریخ ایجاد","تأیید درگاه","کد پیگیری"),lambda o:(o.pk,o.user,o.plan.name,amount(o.amount),o.get_status_display()+(" (آزمایشی)" if o.is_test else ""),date(o.created_at),date(o.verified_at),o.provider_ref or "—"),("user","plan")),
 "visits":("سوابق ورود باشگاه‌ها",("شناسه","باشگاه","رشته","منبع","مبلغ ثبت‌شده","تاریخ"),lambda o:(o.pk,o.gym.name,o.sport or "—",o.get_source_display(),amount(o.price),date(o.created_at)),("gym","sport")),
 "payouts":("پرداخت‌های تسویه",("شناسه","باشگاه","مبلغ (تومان)","کد پیگیری","تاریخ پرداخت"),lambda o:(o.pk,o.gym.name,amount(o.amount),o.reference,date(o.paid_at)),("gym",)),
 "settlements":("تسویه‌های هفتگی",("شناسه","باشگاه","شروع دوره","مبلغ (تومان)","آقایان","بانوان","نامشخص","تعداد ورود","تأیید"),lambda o:(o.pk,o.gym.name,jalali(o.period_start),amount(o.amount),amount(confirmed_breakdown(o)["male"]["amount"]),amount(confirmed_breakdown(o)["female"]["amount"]),amount(confirmed_breakdown(o)["unknown"]["amount"]),o.visit_count,date(o.confirmed_at)),("gym",)),
 "coach-payments":("پرداخت‌های پلن مربی",("شناسه","مربی","پلن","مبلغ (تومان)","وضعیت","تاریخ"),lambda o:(o.pk,o.user,o.plan.name,amount(o.amount),o.get_status_display()+(" (آزمایشی)" if o.is_test else ""),date(o.created_at)),("user","plan")),
 "coach-subscriptions":("اشتراک‌های مربیان",("شناسه","مربی","پلن","شروع","پایان","منبع"),lambda o:(o.pk,o.user,o.plan.name,date(o.starts_at),date(o.ends_at),o.get_source_display()),("user","plan")),
}

DETAILS={
 **HISTORY,
 "tokens":("توکن ورود",("شناسه","کاربر","باشگاه","وضعیت","زمان صدور","اعتبار تا","زمان استفاده"),lambda o:(o.pk,o.subscription.user,o.gym or "سراسری",o.get_status_display(),date(o.issued_at),date(o.valid_until),date(o.used_at)),("subscription__user","gym")),
 "subscriptions":("اشتراک ورزشکار",("شناسه","کاربر","پلن","وضعیت","مدت شروع","پایان","توکن کل","مصرف‌شده","مبلغ پرداختی"),lambda o:(o.pk,o.user,o.plan.name,o.get_status_display(),date(o.start_date),date(o.end_date),o.tokens_total,o.tokens_used,amount(o.paid_amount)),("user","plan")),
 "reviews":("نظر کاربر",("شناسه","باشگاه","نام","امتیاز","متن نظر","تاریخ"),lambda o:(o.pk,o.gym.name,o.name,o.rating,o.comment,date(o.created_at)),("gym",)),
}

@platform_staff_required
@require_GET
def history_list(request,resource):
    if resource not in HISTORY:raise Http404
    title,columns,project,related=HISTORY[resource]
    qs=SPECS[resource].model.objects.select_related(*related).order_by("-pk")
    page=_paginate(request,qs)
    rows=[{"pk":o.pk,"cells":project(o),"selectable":resource=="coach-subscriptions" and o.source=="admin"} for o in page]
    return render(request,"platform_admin/history_list.html",{"title":title,"columns":columns,"rows":rows,"page_obj":page,"resource":resource})

@platform_staff_required
@require_GET
def history_detail(request,resource,pk):
    if resource not in DETAILS:raise Http404
    title,columns,project,related=DETAILS[resource]
    obj=get_object_or_404(SPECS[resource].model.objects.select_related(*related),pk=pk)
    return render(request,"platform_admin/history_detail.html",{"title":title,"info_rows":zip(columns,project(obj)),
        "back_url":reverse("platform_admin:"+SPECS[resource].route),"record_id":pk,"resource":resource})
