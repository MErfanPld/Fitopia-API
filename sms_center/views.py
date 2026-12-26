from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from gym.models import Gym
from . import gateways, services
from .models import Campaign, Preference, PreferenceEvent, Recipient


def superuser_required(fn):
    @wraps(fn)
    @never_cache
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("platform_admin:login")
        if not request.user.is_active or not request.user.is_superuser:
            return HttpResponseForbidden("فقط مدیر ارشد اجازه ارسال پیامک دارد.")
        return fn(request, *args, **kwargs)
    return wrapped


class ComposeForm(forms.Form):
    audience = forms.ChoiceField(choices=services.AUDIENCES, label="مخاطبان", widget=forms.Select(attrs={"class":"form-select"}))
    target = forms.IntegerField(required=False, min_value=1, label="شناسه مخاطب مشخص", widget=forms.HiddenInput())
    message = forms.CharField(label="متن پیامک", min_length=3, max_length=1000, widget=forms.Textarea(attrs={"class":"form-control","rows":5}))
    promotional = forms.ChoiceField(label="نوع پیام", choices=[("0", "اطلاع‌رسانی عملیاتی"), ("1", "تبلیغاتی — فقط رضایت‌داده‌ها")], widget=forms.Select(attrs={"class":"form-select"}))

    def clean(self):
        data = super().clean()
        if data.get("audience") in ("user", "gym") and not data.get("target"):
            self.add_error("target","مخاطب را از نتایج جستجو انتخاب کنید.")
        return data


@superuser_required
@csrf_protect
@require_http_methods(["GET","POST"])
def index(request):
    initial = {}
    target_label = ""
    if request.method == "GET":
        kind = request.GET.get("audience")
        target = request.GET.get("target", "")
        if kind in ("user","gym") and target.isascii() and target.isdigit() and len(target) <= 10:
            queryset = (get_user_model().objects.filter(is_active=True) if kind == "user" else Gym.objects.public())
            obj = queryset.filter(pk=int(target)).first()
            if obj:
                initial = {"audience":kind,"target":obj.pk}
                target_label = str(obj)
    form = ComposeForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            campaign = services.make_preview(request.user, data["audience"], data["target"], data["message"], data["promotional"]=="1")
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            return redirect("sms_center:detail", pk=campaign.pk)
    campaigns = Campaign.objects.annotate(recipient_count=Count("recipients")).select_related("created_by").order_by("-pk")
    page = Paginator(campaigns, 20).get_page(request.GET.get("page"))
    return render(request,"sms_center/index.html", {"form":form,"page":page,"ready":gateways.ready(),"target_label":target_label})


@superuser_required
@require_GET
def lookup(request):
    kind = request.GET.get("kind")
    term = request.GET.get("q","").strip()[:100]
    if not term:
        return JsonResponse({"results":[]})
    if kind == "user":
        query = Q(full_name__icontains=term) | Q(username__icontains=term) | Q(phone_number__icontains=term)
        if term.isascii() and term.isdigit() and len(term)<=10:
            query |= Q(pk=int(term))
        rows = get_user_model().objects.filter(is_active=True).filter(query).order_by("pk")[:30]
        results = [{"id": u.pk,"label":f"{u} — {u.phone_number or 'بدون موبایل'}"} for u in rows]
    elif kind == "gym":
        query = Q(name__icontains=term) | Q(phone__icontains=term)
        if term.isascii() and term.isdigit() and len(term)<=10:
            query |= Q(pk=int(term))
        results = [{"id":gym.pk,"label":gym.name} for gym in Gym.objects.public().filter(query).order_by("pk")[:30]]
    else:
        results = []
    return JsonResponse({"results":results})


@superuser_required
@require_GET
def detail(request, pk):
    campaign = get_object_or_404(Campaign.objects.select_related("created_by","confirmed_by"), pk=pk)
    rows = campaign.recipients.order_by("pk")
    counts = dict(rows.values_list("state").annotate(n=Count("pk")))
    page = Paginator(rows, 50).get_page(request.GET.get("page"))
    for row in page.object_list:
        row.masked_phone = f"{row.phone[:4]}***{row.phone[-4:]}"
    return render(request,"sms_center/detail.html", {
        "campaign":campaign,"page":page,"total":sum(counts.values()),"counts": [(label, counts.get(state,0)) for state,label in Recipient.State.choices],
        "can_confirm":campaign.created_by_id==request.user.pk and campaign.state==Campaign.State.DRAFT,
        "ready":gateways.ready(),
    })


@superuser_required
@csrf_protect
@require_POST
def confirm(request, pk):
    campaign = get_object_or_404(Campaign, pk=pk)
    if not gateways.ready():
        messages.error(request, "درگاه متن آزاد فعال نیست؛ هیچ پیامکی در صف قرار نگرفت.")
    elif request.POST.get("confirm") != "yes":
        messages.error(request,"برای ارسال، تأیید صریح الزامی است.")
    else:
        try:
            services.confirm(campaign, request.user)
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        else:
            messages.success(request,"ارسال در صف ثبت شد؛ وضعیت پذیرش درگاه پس از پردازش نمایش داده می‌شود.")
    return redirect("sms_center:detail", pk=pk)


@superuser_required
@csrf_protect
@require_POST
def cancel(request, pk):
    with transaction.atomic():
        now=timezone.now()
        changed = Campaign.objects.filter(pk=pk, state=Campaign.State.DRAFT, created_by=request.user).update(state=Campaign.State.CANCELLED, cancelled_at=now, cancelled_by=request.user)
        if changed:
            Recipient.objects.filter(campaign_id=pk, state=Recipient.State.PENDING).update(state=Recipient.State.CANCELLED,finished_at=now)
    if not changed:
        messages.error(request, "فقط پیش‌نمایش تأییدنشده خودتان قابل لغو است.")
    return redirect("sms_center:detail",pk=pk)


class PreferenceForm(forms.Form):
    phone = forms.CharField(label="شماره موبایل", max_length=30, widget=forms.TextInput(attrs={"class":"form-control","dir":"ltr","inputmode":"tel"}))
    state = forms.ChoiceField(label="وضعیت", choices=Preference.State.choices, widget=forms.Select(attrs={"class":"form-select"}))
    reason = forms.CharField(label="مستند درخواست یا رضایت", max_length=300, widget=forms.Textarea(attrs={"class":"form-control","rows":2}))
    def clean_phone(self):
        normalized = services.normalized(self.cleaned_data["phone"])
        if not normalized:
            raise forms.ValidationError("شماره موبایل معتبر نیست.")
        return normalized


@superuser_required
@csrf_protect
@require_http_methods(["GET","POST"])
def preferences(request):
    form = PreferenceForm(request.POST or None)
    if request.method=="POST" and form.is_valid():
        data=form.cleaned_data
        with transaction.atomic():
            Preference.objects.update_or_create(phone=data["phone"], defaults={"state":data["state"]})
            PreferenceEvent.objects.create(**data,actor=request.user)
        messages.success(request,"درخواست ثبت شد. پیام‌های تأییدنشده نیز در لحظه پردازش بررسی می‌شوند.")
        return redirect("sms_center:preferences")
    rows = PreferenceEvent.objects.select_related("actor").order_by("-pk")
    page = Paginator(rows, 30).get_page(request.GET.get("page"))
    return render(request,"sms_center/preferences.html",{"form":form,"page":page})

@superuser_required
@csrf_protect
@require_POST
def stop_queue(request, pk):
    campaign = get_object_or_404(Campaign, pk=pk)
    if request.POST.get("confirm") != "yes":
        messages.error(request, "برای توقف صف تأیید لازم است.")
    else:
        try:
            count = services.cancel_pending(campaign, request.user)
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        else:
            messages.success(request, f"{count} گیرندهٔ بدون تلاش ارسال لغو شد؛ وضعیت سایر گیرنده‌ها دست‌نخورده است.")
    return redirect("sms_center:detail", pk=pk)
