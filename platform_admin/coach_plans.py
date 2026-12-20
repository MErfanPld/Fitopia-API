"""Coach subscription management for the platform administrator."""
from django.contrib import messages
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from coach_panel.models import CoachPlan, CoachPlanPayment, CoachPlanSubscription
from .decorators import platform_staff_required
from .forms import CoachPlanForm
from .views import _paginate


@platform_staff_required
def coach_plans_list(request):
    plans = CoachPlan.objects.annotate(sub_count=Count("subscriptions")).order_by("sort_order", "price")
    payments = _paginate(request, CoachPlanPayment.objects.select_related("user", "plan").order_by("-created_at"), 20)
    subscriptions = CoachPlanSubscription.objects.select_related("user", "plan").order_by("-created_at")[:15]
    return render(request, "platform_admin/coach_plans_list.html", {
        "plans": plans, "payments": payments, "subscriptions": subscriptions,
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
