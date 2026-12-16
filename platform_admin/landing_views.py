"""مدیریت محتوای لندینگ و تیکت‌های پشتیبانی کاربران اپ در پنل اختصاصی."""
from django import forms
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import SupportTicket
from landing.models import GymPartnershipRequest, LandingSettings, Partner, Testimonial

from .jalali import jalali
from .decorators import platform_staff_required
from .views import _paginate

_CTRL = {"class": "form-control"}
_SEL = {"class": "form-select"}
_CHK = {"class": "form-check-input"}


def _widgets(model, fields):
    """ویجت‌های هم‌شکل با بقیهٔ فرم‌های پنل."""
    out = {}
    for name in fields:
        f = model._meta.get_field(name)
        t = f.get_internal_type()
        if t == "FileField":
            out[name] = forms.ClearableFileInput(attrs={**_CTRL, "accept": "video/mp4,video/webm"})
        elif t == "BooleanField":
            out[name] = forms.CheckboxInput(attrs=_CHK)
        elif getattr(f, "choices", None):
            out[name] = forms.Select(attrs=_SEL)
        elif t == "TextField":
            out[name] = forms.Textarea(attrs={**_CTRL, "rows": 4})
        elif t in ("URLField", "EmailField"):
            out[name] = forms.TextInput(attrs={**_CTRL, "dir": "ltr"})
        elif t in ("PositiveIntegerField", "PositiveSmallIntegerField"):
            out[name] = forms.NumberInput(attrs=_CTRL)
        else:
            out[name] = forms.TextInput(attrs=_CTRL)
    return out


def _form(model_cls, field_names):
    return forms.modelform_factory(model_cls, fields=field_names, widgets=_widgets(model_cls, field_names))


SETTINGS_FIELDS = ["tutorial_video", "tutorial_url", "contact_phone", "contact_email", "address", "instagram_url", "telegram_url", "x_url", "linkedin_url",
                   "enamad_url", "enamad_image_url", "show_stats", "stat_gyms", "stat_users", "stat_active_subscriptions",
                   "stat_visits", "show_partner_gyms_auto"]


import html as _html  # noqa: E402
import re as _re  # noqa: E402


def extract_enamad(value, want):
    """
    کد HTML اینماد را هم می‌پذیرد: <a href='…'><img src='…'></a>.
    want="href" ⇒ لینک تأیید، want="src" ⇒ آدرس تصویر. اگر متن ساده (URL) باشد همان برمی‌گردد.
    """
    v = (value or "").strip()
    if "<" not in v:
        return v
    m = _re.search(r"<a\b[^>]*\bhref\s*=\s*['\"]([^'\"]+)['\"]" if want == "href" else r"<img\b[^>]*\bsrc\s*=\s*['\"]([^'\"]+)['\"]", v, _re.I)
    return _html.unescape(m.group(1)).strip() if m else v


def enamad_logo_from_link(link):
    """اینماد: تصویر نماد همیشه logo.aspx با همان id و Code لینک تأیید است (برای کد بریده‌شده/ناقص)."""
    from urllib.parse import parse_qs, urlencode, urlparse

    q = parse_qs(urlparse(link).query)
    if "id" in q and "Code" in q:
        return "https://trustseal.enamad.ir/logo.aspx?" + urlencode({"id": q["id"][0], "Code": q["Code"][0]})
    return ""


class _SettingsForm(_form(LandingSettings, SETTINGS_FIELDS)):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        for name in ("enamad_url", "enamad_image_url"):
            self.fields[name].widget = forms.Textarea(attrs={**_CTRL, "rows": 2, "dir": "ltr"})
            self.fields[name].help_text = "می‌توانید کل کد HTML اینماد را همین‌جا بچسبانید؛ لینک لازم خودکار برداشته می‌شود."
        if self.data:
            data = self.data.copy()
            # each field is parsed on its own; either field may hold the whole snippet
            both = (data.get("enamad_url", "") or "") + " " + (data.get("enamad_image_url", "") or "")
            href = extract_enamad(both, "href") if "<a" in both.lower() else ""
            for name, want in (("enamad_url", "href"), ("enamad_image_url", "src")):
                v = (data.get(name) or "").strip()
                if "<" in v:
                    got = extract_enamad(v, want)
                    data[name] = got if got and "<" not in got else ""
                if want == "src" and not data.get(name) and href:
                    data[name] = enamad_logo_from_link(href)
                if want == "href" and not data.get(name) and href:
                    data[name] = href
            self.data = data

    def _clean_https(self, name):
        v = self.cleaned_data.get(name) or ""
        if v and not (v.startswith("https://trustseal.enamad.ir/") or v.startswith("https://")):
            raise forms.ValidationError("آدرس باید با https شروع شود.")
        return v

    def clean_enamad_url(self):
        return self._clean_https("enamad_url")

    def clean_enamad_image_url(self):
        return self._clean_https("enamad_image_url")


@platform_staff_required
@require_http_methods(["GET", "POST"])
def landing_settings(request):
    obj = LandingSettings.load()
    form = _SettingsForm(request.POST if request.method == "POST" else None, request.FILES, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "تنظیمات لندینگ ذخیره شد (حداکثر تا ۵ دقیقه بعد روی سایت دیده می‌شود).")
        return redirect("platform_admin:landing_settings")
    return render(request, "platform_admin/generic_form.html", {
        "form": form, "title": "تنظیمات لندینگ (ویدیو، تماس، شبکه‌های اجتماعی، آمار)", "back_url": "platform_admin:dashboard"})


def _crud(model_cls, field_names, *, key, title, icon, sub, columns, row):
    """list / create / edit / delete برای مدل‌های سادهٔ لندینگ."""
    list_name, create_name, edit_name, delete_name = (f"platform_admin:{key}_{s}" for s in ("list", "create", "edit", "delete"))
    form_cls = _form(model_cls, field_names)

    @platform_staff_required
    def list_view(request):
        page = _paginate(request, model_cls.objects.all())
        rows = [{"cells": row(o), "edit_url": edit_name, "pk": o.pk} for o in page]
        return render(request, "platform_admin/landing_list.html", {
            "title": title, "icon": icon, "sub": sub, "columns": columns, "rows": rows, "page_obj": page,
            "create_url": create_name})

    @platform_staff_required
    @require_http_methods(["GET", "POST"])
    def create_view(request):
        form = form_cls(request.POST or None)
        if request.method == "POST" and form.is_valid():
            form.save()
            messages.success(request, "ذخیره شد.")
            return redirect(list_name)
        return render(request, "platform_admin/generic_form.html", {"form": form, "title": f"افزودن — {title}", "back_url": list_name})

    @platform_staff_required
    @require_http_methods(["GET", "POST"])
    def edit_view(request, pk):
        obj = get_object_or_404(model_cls, pk=pk)
        form = form_cls(request.POST or None, instance=obj)
        if request.method == "POST" and form.is_valid():
            form.save()
            messages.success(request, "ذخیره شد.")
            return redirect(list_name)
        return render(request, "platform_admin/generic_form.html", {
            "form": form, "title": f"ویرایش — {title}", "back_url": list_name, "delete_url": delete_name, "delete_pk": pk})

    @platform_staff_required
    @require_POST
    def delete_view(request, pk):
        get_object_or_404(model_cls, pk=pk).delete()
        messages.warning(request, "حذف شد.")
        return redirect(list_name)

    return list_view, create_view, edit_view, delete_view


_yes = lambda b: "نمایش" if b else "پنهان"  # noqa: E731

testimonial_list, testimonial_create, testimonial_edit, testimonial_delete = _crud(
    Testimonial, ["name", "role", "text", "is_active", "order"], key="testimonial",
    title="نظرات کاربران لندینگ", icon="chat-quote", sub="فقط نظرهای واقعی وارد کنید؛ بدون نظر فعال، این بخش در سایت دیده نمی‌شود",
    columns=["نام", "سمت", "متن", "وضعیت", "ترتیب"], row=lambda o: [o.name, o.role, o.text[:90], _yes(o.is_active), o.order])

partner_list, partner_create, partner_edit, partner_delete = _crud(
    Partner, ["name", "is_active", "order"], key="partner",
    title="باشگاه‌های همکار لندینگ", icon="building-check", sub="اگر این فهرست خالی باشد، نام باشگاه‌های ثبت‌شده نمایش داده می‌شود",
    columns=["نام", "وضعیت", "ترتیب"], row=lambda o: [o.name, _yes(o.is_active), o.order])


# ── درخواست‌های ثبت باشگاه (فقط وضعیت و یادداشت قابل تغییر است) ─────────────
@platform_staff_required
def partnership_requests(request):
    qs = GymPartnershipRequest.objects.all()
    status = request.GET.get("status")
    if status in dict(GymPartnershipRequest.STATUS_CHOICES):
        qs = qs.filter(status=status)
    page = _paginate(request, qs)
    rows = [{"cells": [o.gym_name, o.owner_name, o.phone, o.city or "—", o.get_status_display(), jalali(o.created_at, "%Y/%m/%d %H:%M")],
             "edit_url": "platform_admin:partnership_request_edit", "pk": o.pk} for o in page]
    return render(request, "platform_admin/landing_list.html", {
        "title": "درخواست‌های ثبت باشگاه", "icon": "building-add", "sub": "فرم «ثبت باشگاه» سایت لندینگ",
        "columns": ["باشگاه", "مسئول", "تماس", "شهر", "وضعیت", "تاریخ"], "rows": rows, "page_obj": page})


class _PartnershipForm(forms.ModelForm):
    class Meta:
        model = GymPartnershipRequest
        fields = ["status", "admin_note"]
        widgets = {"status": forms.Select(attrs=_SEL), "admin_note": forms.Textarea(attrs={**_CTRL, "rows": 3})}


@platform_staff_required
@require_http_methods(["GET", "POST"])
def partnership_request_edit(request, pk):
    obj = get_object_or_404(GymPartnershipRequest, pk=pk)
    form = _PartnershipForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "وضعیت درخواست ذخیره شد.")
        return redirect("platform_admin:partnership_requests")
    info = [("باشگاه", obj.gym_name), ("مسئول", obj.owner_name), ("تماس", obj.phone), ("شهر", obj.city or "—"),
            ("نشانی", obj.address or "—"), ("توضیحات", obj.message or "—")]
    return render(request, "platform_admin/generic_form.html", {
        "form": form, "title": f"درخواست: {obj.gym_name}", "back_url": "platform_admin:partnership_requests", "info_rows": info})


# ── تیکت‌های پشتیبانی کاربران اپ ───────────────────────────────────────────
@platform_staff_required
def support_tickets(request):
    qs = SupportTicket.objects.select_related("user")
    status = request.GET.get("status")
    if status in dict(SupportTicket.STATUS_CHOICES):
        qs = qs.filter(status=status)
    page = _paginate(request, qs)
    rows = [{"cells": [o.subject, o.user.full_name or o.user.phone_number, o.user.phone_number, o.get_status_display(),
                       jalali(o.created_at, "%Y/%m/%d %H:%M")],
             "edit_url": "platform_admin:support_ticket_reply", "pk": o.pk} for o in page]
    return render(request, "platform_admin/landing_list.html", {
        "title": "تیکت‌های کاربران اپ", "icon": "life-preserver", "sub": "پیام‌های پشتیبانیِ کاربران اپلیکیشن",
        "columns": ["موضوع", "کاربر", "موبایل", "وضعیت", "تاریخ"], "rows": rows, "page_obj": page})


class _ReplyForm(forms.ModelForm):
    class Meta:
        model = SupportTicket
        fields = ["admin_reply", "status"]
        labels = {"admin_reply": "پاسخ به کاربر (در اپ نمایش داده می‌شود)"}
        widgets = {"admin_reply": forms.Textarea(attrs={**_CTRL, "rows": 5}), "status": forms.Select(attrs=_SEL)}


@platform_staff_required
@require_http_methods(["GET", "POST"])
def support_ticket_reply(request, pk):
    obj = get_object_or_404(SupportTicket.objects.select_related("user"), pk=pk)
    form = _ReplyForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        t = form.save(commit=False)
        if "admin_reply" in form.changed_data and t.admin_reply.strip():
            t.replied_at = timezone.now()
            if "status" not in form.changed_data and t.status == "open":
                t.status = "answered"
        t.save()
        messages.success(request, "پاسخ ذخیره شد.")
        return redirect("platform_admin:support_tickets")
    info = [("کاربر", obj.user.full_name or "—"), ("موبایل", obj.user.phone_number), ("موضوع", obj.subject), ("پیام کاربر", obj.message)]
    return render(request, "platform_admin/generic_form.html", {
        "form": form, "title": f"تیکت #{obj.pk}", "back_url": "platform_admin:support_tickets", "info_rows": info})
