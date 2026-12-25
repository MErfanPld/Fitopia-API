"""Coach subscription management for the platform administrator."""
from django.contrib import messages
from django.db.models import Count
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from coach_panel.models import CoachPlan, CoachPlanPayment, CoachPlanSubscription
from .decorators import platform_staff_required
from .forms import CoachPlanForm
from .views import _paginate


@platform_staff_required
def coach_plans_list(request):
    plans = CoachPlan.objects.annotate(sub_count=Count("subscriptions")).order_by("sort_order", "price")
    page = _paginate(request, plans)
    payments = Paginator(CoachPlanPayment.objects.select_related("user", "plan").order_by("-created_at"), 20).get_page(request.GET.get("payments_page"))
    subscriptions = CoachPlanSubscription.objects.select_related("user", "plan").order_by("-created_at")[:15]
    return render(request, "platform_admin/coach_plans_list.html", {
        "plans": page, "page_obj": page, "payments": payments, "subscriptions": subscriptions,
    })


@platform_staff_required
@require_http_methods(["GET", "POST"])
def coach_plan_edit(request, pk=None):
    plan = get_object_or_404(CoachPlan, pk=pk) if pk else None
    form = CoachPlanForm(request.POST or None, instance=plan)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        messages.success(request, f"پلن مربی «{saved.name}» ذخیره شد.")
        return redirect("platform_admin:coach_plans_list")
    return render(request, "platform_admin/coach_plan_form.html", {"form": form, "plan": plan})


@platform_staff_required
@require_POST
def coach_plan_delete(request, pk):
    from django.db import transaction
    from .collection_tools import has_dependencies
    with transaction.atomic():
        plan = get_object_or_404(CoachPlan.objects.select_for_update(), pk=pk)
        if plan.is_free or has_dependencies(plan):
            messages.error(request, "پلن پیش‌فرض یا دارای سابقهٔ خرید و اشتراک قابل حذف نیست.")
            return redirect("platform_admin:coach_plan_edit", pk=pk)
        plan.delete()
    messages.success(request, "پلن مربی حذف شد.")
    return redirect("platform_admin:coach_plans_list")

@platform_staff_required
@require_http_methods(["GET", "POST"])
def coach_plan_grant(request):
    from django import forms
    from django.contrib.auth import get_user_model
    from django.contrib.admin.models import LogEntry, ADDITION
    from django.contrib.contenttypes.models import ContentType
    from django.db.models import Q
    from django.db import transaction
    from coach_panel.business import activate_plan
    class GrantForm(forms.Form):
        identifier=forms.CharField(label="موبایل یا نام کاربری مربی",max_length=150,widget=forms.TextInput(attrs={"class":"form-control","dir":"ltr"}))
        plan=forms.ModelChoiceField(label="پلن اعطایی",queryset=CoachPlan.objects.filter(is_active=True,is_free=False),widget=forms.Select(attrs={"class":"form-select"}))
        confirm=forms.BooleanField(label="تأیید می‌کنم که اشتراک توسط مدیر اعطا می‌شود و پرداخت بانکی ثبت نمی‌شود.",widget=forms.CheckboxInput(attrs={"class":"form-check-input"}))
    form=GrantForm(request.POST if request.method=="POST" else None)
    if request.method=="POST" and form.is_valid():
        identifier=form.cleaned_data["identifier"].strip()
        User=get_user_model()
        with transaction.atomic():
            matches=list(User.objects.filter(Q(phone_number=identifier)|Q(username=identifier),is_active=True,coach_profiles__is_active=True).distinct()[:2])
            plan=CoachPlan.objects.select_for_update().filter(pk=form.cleaned_data["plan"].pk,is_active=True,is_free=False).first()
            if len(matches)!=1 or not plan:
                form.add_error(None,"مربی فعال و پلن معتبر را انتخاب کنید.")
            else:
                user=User.objects.select_for_update().get(pk=matches[0].pk)
                if not user.is_active or not user.coach_profiles.filter(is_active=True).exists() or not plan.price or not plan.features or 0<plan.student_limit<=2:
                    form.add_error(None,"حساب یا تنظیمات پلن برای اعطای اشتراک معتبر نیست.")
                else:
                    sub=activate_plan(user,plan,source="admin")
                    LogEntry.objects.create(user=request.user,content_type=ContentType.objects.get_for_model(CoachPlanSubscription),
                        object_id=str(sub.pk),object_repr=f"اشتراک مربی #{sub.pk}",action_flag=ADDITION,change_message="Platform coach plan grant")
                    messages.success(request,"اشتراک اعطایی مربی ثبت شد؛ هیچ تراکنش بانکی ایجاد نشد.")
                    return redirect("platform_admin:history_coach_subscriptions")
    return render(request,"platform_admin/generic_form.html",{"form":form,"title":"اعطای اشتراک مربی","back_url":"platform_admin:history_coach_subscriptions"})
