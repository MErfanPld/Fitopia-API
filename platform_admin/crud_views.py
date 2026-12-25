"""CRUD اضافی پنل ادمین: امکانات، دسته/رشته، مربی، توکن، کاربر جدید."""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from gym.models import GymCoach, GymFacility, Sport, SportCategory
from tokens.models import GymToken

from .decorators import platform_staff_required
from .forms import (
    CoachForm,
    FacilityForm,
    SportCategoryForm,
    SportForm,
)
from .views import _paginate
from .user_security import SafeUserCreateForm, may_manage_platform_account

User = get_user_model()


# ── Users create / delete ─────────────────────────────────

@platform_staff_required
@require_http_methods(["GET", "POST"])
def user_create(request):
    form = SafeUserCreateForm(request.POST or None, request.FILES or None, actor=request.user)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        messages.success(request, f"کاربر «{user}» ایجاد شد.")
        return redirect("platform_admin:user_detail", pk=user.pk)
    return render(
        request,
        "platform_admin/generic_form.html",
        {"form": form, "title": "افزودن کاربر", "back_url": "platform_admin:users_list"},
    )


@platform_staff_required
@require_POST
def user_delete(request, pk):
    with transaction.atomic():
        user = get_object_or_404(User.objects.select_for_update(), pk=pk)
        if not may_manage_platform_account(request.user,user):
            messages.error(request, "فقط مدیر کل می‌تواند حساب ادمین پلتفرم را حذف کند.")
            return redirect("platform_admin:user_detail", pk=pk)
        if user.pk == request.user.pk:
            messages.error(request, "نمی‌توانید خودتان را حذف کنید.")
            return redirect("platform_admin:user_detail", pk=pk)
        if user.is_superuser and not User.objects.filter(is_superuser=True, is_active=True).exclude(pk=user.pk).exists():
            messages.error(request, "آخرین مدیر کل فعال قابل حذف نیست.")
            return redirect("platform_admin:user_detail", pk=pk)
        from .collection_tools import has_dependencies
        if has_dependencies(user):
            messages.error(request, "این کاربر دارای سابقه عملیاتی است؛ به جای حذف، حساب را غیرفعال کنید.")
            return redirect("platform_admin:user_detail", pk=pk)
        name = str(user)
        user.delete()
        messages.warning(request, f"کاربر «{name}» حذف شد.")
        return redirect("platform_admin:users_list")


# ── Facilities ────────────────────────────────────────────

@platform_staff_required
def facilities_list(request):
    q = request.GET.get("q", "").strip()
    qs = GymFacility.objects.all().order_by("title")
    return render(
        request,
        "platform_admin/facilities_list.html",
        {"page_obj": _paginate(request, qs), "q": q},
    )


@platform_staff_required
@require_http_methods(["GET", "POST"])
def facility_create(request):
    form = FacilityForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "امکانات اضافه شد.")
        return redirect("platform_admin:facilities_list")
    return render(
        request,
        "platform_admin/generic_form.html",
        {"form": form, "title": "افزودن امکانات", "back_url": "platform_admin:facilities_list"},
    )


@platform_staff_required
@require_http_methods(["GET", "POST"])
def facility_edit(request, pk):
    obj = get_object_or_404(GymFacility, pk=pk)
    form = FacilityForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "امکانات ذخیره شد.")
        return redirect("platform_admin:facilities_list")
    return render(
        request,
        "platform_admin/generic_form.html",
        {
            "form": form,
            "title": f"ویرایش: {obj.title}",
            "back_url": "platform_admin:facilities_list",
            "delete_url": "platform_admin:facility_delete",
            "delete_pk": pk,
        },
    )


@platform_staff_required
@require_POST
def facility_delete(request, pk):
    from .collection_tools import has_dependencies
    with transaction.atomic():
        obj = get_object_or_404(GymFacility.objects.select_for_update(), pk=pk)
        if has_dependencies(obj):
            messages.error(request, "این مورد دارای اطلاعات وابسته است و قابل حذف نیست.")
            return redirect("platform_admin:facilities_list")
        obj.delete()
    messages.warning(request, "امکانات حذف شد.")
    return redirect("platform_admin:facilities_list")


# ── Sport categories ──────────────────────────────────────

@platform_staff_required
def categories_list(request):
    qs = SportCategory.objects.all().order_by("title")
    page = _paginate(request, qs)
    return render(request, "platform_admin/categories_list.html", {"items": page, "page_obj": page})


@platform_staff_required
@require_http_methods(["GET", "POST"])
def category_create(request):
    form = SportCategoryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "دسته‌بندی اضافه شد.")
        return redirect("platform_admin:categories_list")
    return render(
        request,
        "platform_admin/generic_form.html",
        {"form": form, "title": "افزودن دسته‌بندی ورزشی", "back_url": "platform_admin:categories_list"},
    )


@platform_staff_required
@require_http_methods(["GET", "POST"])
def category_edit(request, pk):
    obj = get_object_or_404(SportCategory, pk=pk)
    form = SportCategoryForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "دسته‌بندی ذخیره شد.")
        return redirect("platform_admin:categories_list")
    return render(
        request,
        "platform_admin/generic_form.html",
        {
            "form": form,
            "title": f"ویرایش: {obj.title}",
            "back_url": "platform_admin:categories_list",
            "delete_url": "platform_admin:category_delete",
            "delete_pk": pk,
        },
    )


@platform_staff_required
@require_POST
def category_delete(request, pk):
    from .collection_tools import has_dependencies
    with transaction.atomic():
        obj = get_object_or_404(SportCategory.objects.select_for_update(), pk=pk)
        if has_dependencies(obj):
            messages.error(request, "این مورد دارای اطلاعات وابسته است و قابل حذف نیست.")
            return redirect("platform_admin:categories_list")
        obj.delete()
    messages.warning(request, "دسته‌بندی حذف شد.")
    return redirect("platform_admin:categories_list")


# ── Sports ────────────────────────────────────────────────

@platform_staff_required
def sports_list(request):
    q = request.GET.get("q", "").strip()
    qs = Sport.objects.select_related("category").order_by("category__title", "name")
    return render(
        request,
        "platform_admin/sports_list.html",
        {"page_obj": _paginate(request, qs), "q": q},
    )


@platform_staff_required
@require_http_methods(["GET", "POST"])
def sport_create(request):
    form = SportForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "رشته ورزشی اضافه شد.")
        return redirect("platform_admin:sports_list")
    return render(
        request,
        "platform_admin/generic_form.html",
        {"form": form, "title": "افزودن رشته ورزشی", "back_url": "platform_admin:sports_list"},
    )


@platform_staff_required
@require_http_methods(["GET", "POST"])
def sport_edit(request, pk):
    obj = get_object_or_404(Sport, pk=pk)
    form = SportForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "رشته ذخیره شد.")
        return redirect("platform_admin:sports_list")
    return render(
        request,
        "platform_admin/generic_form.html",
        {
            "form": form,
            "title": f"ویرایش: {obj.name}",
            "back_url": "platform_admin:sports_list",
            "delete_url": "platform_admin:sport_delete",
            "delete_pk": pk,
        },
    )


@platform_staff_required
@require_POST
def sport_delete(request, pk):
    from .collection_tools import has_dependencies
    with transaction.atomic():
        obj = get_object_or_404(Sport.objects.select_for_update(), pk=pk)
        if has_dependencies(obj):
            messages.error(request, "این مورد دارای اطلاعات وابسته است و قابل حذف نیست.")
            return redirect("platform_admin:sports_list")
        obj.delete()
    messages.warning(request, "رشته حذف شد.")
    return redirect("platform_admin:sports_list")


# ── Coaches ───────────────────────────────────────────────

@platform_staff_required
def coaches_list(request):
    q = request.GET.get("q", "").strip()
    qs = GymCoach.objects.select_related("gym", "user").order_by("gym__name", "full_name")
    return render(
        request,
        "platform_admin/coaches_list.html",
        {"page_obj": _paginate(request, qs), "q": q},
    )


@platform_staff_required
@require_http_methods(["GET", "POST"])
def coach_create(request):
    form = CoachForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "مربی اضافه شد.")
        return redirect("platform_admin:coaches_list")
    return render(
        request,
        "platform_admin/generic_form.html",
        {"form": form, "title": "افزودن مربی", "back_url": "platform_admin:coaches_list"},
    )


@platform_staff_required
@require_http_methods(["GET", "POST"])
def coach_edit(request, pk):
    obj = get_object_or_404(GymCoach, pk=pk)
    form = CoachForm(request.POST or None, request.FILES or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "مربی ذخیره شد.")
        return redirect("platform_admin:coaches_list")
    return render(
        request,
        "platform_admin/generic_form.html",
        {
            "form": form,
            "title": f"ویرایش: {obj.full_name}",
            "back_url": "platform_admin:coaches_list",
            "delete_url": "platform_admin:coach_delete",
            "delete_pk": pk,
        },
    )


@platform_staff_required
@require_POST
def coach_delete(request, pk):
    from .collection_tools import has_dependencies
    with transaction.atomic():
        obj = get_object_or_404(GymCoach.objects.select_for_update(), pk=pk)
        if has_dependencies(obj):
            messages.error(request, "این مورد دارای اطلاعات وابسته است و قابل حذف نیست.")
            return redirect("platform_admin:coaches_list")
        obj.delete()
    messages.warning(request, "مربی حذف شد.")
    return redirect("platform_admin:coaches_list")


# ── Tokens ────────────────────────────────────────────────

@platform_staff_required
def tokens_list(request):
    status = request.GET.get("status", "")
    q = request.GET.get("q", "").strip()
    qs = GymToken.objects.select_related(
        "subscription__user", "gym"
    ).order_by("-issued_at")
    return render(
        request,
        "platform_admin/tokens_list.html",
        {"page_obj": _paginate(request, qs, 30), "status": status, "q": q},
    )


@platform_staff_required
@require_POST
def token_expire(request, pk):
    tok = get_object_or_404(GymToken, pk=pk)
    if tok.status == "active":
        tok.expire()
        messages.warning(request, f"توکن {tok.token_code} منقضی شد.")
    else:
        messages.info(request, "این توکن فعال نیست.")
    return redirect("platform_admin:tokens_list")
