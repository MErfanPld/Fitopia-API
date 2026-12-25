import base64
import json
import re
from datetime import timedelta

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Sum, Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters

from gym.models import Gym, GymBankAccount, GymPayout, GymWeeklySettlement
from gym.settlements import aggregate_weeks, financial_summary, summarize_gender, summarize_sports, token_visits
from .jalali import JalaliDateTimeField
from .decorators import platform_staff_required


def cipher(gym_id):
    keys = [settings.SECRET_KEY, *settings.SECRET_KEY_FALLBACKS]
    return MultiFernet([
        Fernet(base64.urlsafe_b64encode(
            salted_hmac("gym.bank", str(gym_id), secret=key, algorithm="sha256").digest()
        )) for key in keys
    ])


def compact(value):
    return re.sub(r"[\s-]", "", value).translate(str.maketrans(
        "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"
    ))


class BankForm(forms.Form):
    card = forms.CharField(label="شماره کارت", required=False, max_length=32)
    iban = forms.CharField(label="شماره شبا", required=False, max_length=48)
    next_payment = JalaliDateTimeField(label="موعد پرداخت بعدی", required=False)

    def clean_card(self):
        card = compact(self.cleaned_data["card"])
        if card and not re.fullmatch("[0-9]{16}", card):
            raise forms.ValidationError("شماره کارت باید ۱۶ رقم باشد.")
        return card

    def clean_iban(self):
        digits = compact(self.cleaned_data["iban"]).upper().removeprefix("IR")
        if not self.cleaned_data["iban"]:
            return ""
        if not re.fullmatch("[0-9]{24}", digits) or int(digits[2:] + "1827" + digits[:2]) % 97 != 1:
            raise forms.ValidationError("شماره شبای معتبر ایران وارد کنید.")
        return "IR" + digits


class PaymentForm(forms.Form):
    amount = forms.IntegerField(label="مبلغ (تومان)", min_value=1, max_value=10**15)
    paid_at = JalaliDateTimeField(label="زمان واقعی پرداخت")
    reference = forms.CharField(label="کد پیگیری بانکی", max_length=80)
    note = forms.CharField(label="توضیحات", max_length=300, required=False)

    def clean_reference(self):
        code = compact(self.cleaned_data["reference"]).upper()
        if not code:
            raise forms.ValidationError("کد پیگیری وارد کنید.")
        return code

    def clean_paid_at(self):
        value = self.cleaned_data["paid_at"]
        if value > timezone.now():
            raise forms.ValidationError("زمان پرداخت نمی‌تواند در آینده باشد.")
        return value


@sensitive_post_parameters("card", "iban")
@never_cache
@platform_staff_required
def gym_account(request, pk):
    gym = get_object_or_404(Gym, pk=pk)
    account = GymBankAccount.objects.filter(gym=gym).first()
    initial = {}
    if account:
        try:
            initial = json.loads(cipher(pk).decrypt(bytes(account.encrypted_details)))
        except InvalidToken:
            messages.error(request, "کلید خواندن اطلاعات بانکی در دسترس نیست.")
            return redirect("platform_admin:gym_detail", pk=pk)
        initial["next_payment"] = account.next_payment

    action = request.POST.get("action")
    bank = BankForm(request.POST if action == "bank" else None, initial=initial)
    payment = PaymentForm(request.POST if action == "payment" else None)
    if bank.is_bound and bank.is_valid():
        details = {key: bank.cleaned_data[key] for key in ("card", "iban")}
        GymBankAccount.objects.update_or_create(gym=gym, defaults={
            "encrypted_details": cipher(pk).encrypt(json.dumps(details).encode()),
            "next_payment": bank.cleaned_data["next_payment"],
        })
        messages.success(request, "اطلاعات حساب ذخیره شد.")
        return redirect("platform_admin:gym_account", pk=pk)
    if payment.is_bound and payment.is_valid():
        data = payment.cleaned_data.copy()
        with transaction.atomic():
            locked_gym = Gym.objects.select_for_update().get(pk=gym.pk)
            _, created = GymPayout.objects.get_or_create(
                gym=locked_gym, reference=data.pop("reference"), defaults={**data, "recorded_by": request.user}
            )
        if created:
            messages.success(request, "پرداخت ثبت شد.")
            return redirect("platform_admin:gym_account", pk=pk)
        payment.add_error("reference", "این کد پیگیری قبلاً برای این باشگاه ثبت شده است.")

    if action == "confirm_week":
        start = request.POST.get("period_start", "")
        from .jalali import panel_date
        try:
            day = panel_date(start)
        except (ValueError, TypeError):
            day = None
        if day is None or day.weekday() != 2 or day + timedelta(days=7) > timezone.localdate():
            messages.error(request, "فقط دوره کامل چهارشنبه تا سه‌شنبه قابل تسویه است.")
            return redirect("platform_admin:gym_account", pk=pk)
        end = day + timedelta(days=7)
        # Match an existing bank transfer, or explicitly record a completed
        # transfer using its real reference, amount and time. No fake WEEK IDs.
        weekly_payment = PaymentForm(request.POST)
        if not weekly_payment.is_valid():
            for field_errors in weekly_payment.errors.values():
                for error in field_errors:
                    messages.error(request, error)
            return redirect("platform_admin:gym_account", pk=pk)
        with transaction.atomic():
            gym = Gym.objects.select_for_update().get(pk=pk)
            if GymWeeklySettlement.objects.filter(gym=gym, period_start=day).exists():
                messages.error(request, "پرداخت این هفته قبلاً تأیید شده است.")
                return redirect("platform_admin:gym_account", pk=pk)
            visits = token_visits(gym.visits.all())
            rows = visits.filter(settlement_at__date__gte=day, settlement_at__date__lt=end)
            summary = rows.aggregate(total=Sum("price", default=0), count=Count("id"))
            if not summary["count"] or summary["total"] <= 0:
                messages.error(request, "این هفته مبلغ قابل پرداخت ندارد.")
                return redirect("platform_admin:gym_account", pk=pk)
            data = weekly_payment.cleaned_data
            if data["amount"] != summary["total"] or timezone.localtime(data["paid_at"]).date() < end:
                messages.error(request, "مبلغ باید با سهم قطعی دوره برابر و واریز پس از پایان دوره باشد.")
                return redirect("platform_admin:gym_account", pk=pk)
            payout = GymPayout.objects.filter(gym=gym, reference=data["reference"]).first()
            if payout:
                linked = GymWeeklySettlement.objects.filter(payout=payout).exists()
                # Minute-resolution form mirrors recorded payment input.
                if (linked or payout.amount != summary["total"]
                    or payout.paid_at.replace(second=0, microsecond=0) != data["paid_at"].replace(second=0, microsecond=0)):
                    messages.error(request, "کد پیگیری متعلق به پرداخت متفاوت یا دوره دیگری است.")
                    return redirect("platform_admin:gym_account", pk=pk)
            else:
                # A prior unallocated transfer is real cash, not additional
                # receivable. Avoid booking more than the recorded net balance.
                paid = gym.payouts.aggregate(total=Sum("amount", default=0))["total"]
                earned = visits.aggregate(total=Sum("price", default=0))["total"]
                if earned - paid < summary["total"]:
                    messages.error(request, "مانده حساب کافی نیست. ابتدا پرداخت‌های قبلی را با دوره صحیح تطبیق دهید.")
                    return redirect("platform_admin:gym_account", pk=pk)
                payout = GymPayout.objects.create(gym=gym, **data, recorded_by=request.user)
            GymWeeklySettlement.objects.create(
                gym=gym, period_start=day, amount=summary["total"], visit_count=summary["count"],
                gender_breakdown=summarize_gender(rows), sport_breakdown=summarize_sports(rows),
                confirmed_by=request.user, payout=payout,
            )
            messages.success(request, "پرداخت هفتگی ثبت و تأیید شد.")
        return redirect("platform_admin:gym_account", pk=pk)

    for form in (bank, payment):
        for field in form.fields.values():
            field.widget.attrs.update({"class": "form-control", "autocomplete": "off"})
    visits = token_visits(gym.visits.all())
    payouts = gym.payouts.all()
    history = payouts.select_related("recorded_by", "weekly_settlement").order_by("-paid_at", "-pk")
    show_visits = request.GET.get("tab") == "visits" and not payment.is_bound
    if show_visits:
        history = visits.select_related("sport").order_by("-settlement_at", "-pk")
    confirmed = {item.period_start: item for item in gym.weekly_settlements.select_related("payout").all()}
    all_weeks = aggregate_weeks(visits, confirmed)
    finances = financial_summary(all_weeks, payouts)
    earned, paid = finances["earned_total"], finances["paid_total"]
    weeks = sorted(all_weeks.values(), key=lambda row: row["period_start"], reverse=True)
    for week in weeks:
        week["start"], week["end"], week["total"] = week["period_start"], week["period_end"], week["amount"]
    ordinary = visits.filter(pricing_window=0).aggregate(count=Count("pk"), amount=Sum("price", default=0))
    quiet_1 = visits.filter(pricing_window=1).aggregate(count=Count("pk"), amount=Sum("price", default=0))
    quiet_2 = visits.filter(pricing_window=2).aggregate(count=Count("pk"), amount=Sum("price", default=0))
    unknown = visits.exclude(pricing_window__in=(0, 1, 2)).aggregate(count=Count("pk"), amount=Sum("price", default=0))
    return render(request, "platform_admin/gym_account.html", {
        "gym": gym, "bank": bank, "payment": payment, "earned": earned, "paid": paid,
        "balance": earned - paid, "finances": finances, "visits": visits.count(), "ordinary": ordinary, "quiet_1": quiet_1, "quiet_2": quiet_2, "unknown": unknown, "weeks": weeks,
        "show_visits": show_visits, "page_obj": Paginator(history, 25).get_page(request.GET.get("page")),
    })
