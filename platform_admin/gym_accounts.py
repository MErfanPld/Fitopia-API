import base64
import json
import re

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters

from gym.models import Gym, GymBankAccount, GymPayout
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


def date_field(label, required=True):
    return forms.DateTimeField(label=label, required=required, widget=forms.DateTimeInput(
        format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}
    ))


class BankForm(forms.Form):
    card = forms.CharField(label="شماره کارت", required=False, max_length=32)
    iban = forms.CharField(label="شماره شبا", required=False, max_length=48)
    next_payment = date_field("موعد پرداخت بعدی", required=False)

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
    paid_at = date_field("زمان واقعی پرداخت")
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
        _, created = GymPayout.objects.get_or_create(
            gym=gym, reference=data.pop("reference"), defaults={**data, "recorded_by": request.user}
        )
        if created:
            messages.success(request, "پرداخت ثبت شد.")
            return redirect("platform_admin:gym_account", pk=pk)
        payment.add_error("reference", "این کد پیگیری قبلاً برای این باشگاه ثبت شده است.")

    for form in (bank, payment):
        for field in form.fields.values():
            field.widget.attrs.update({"class": "form-control", "dir": "auto", "autocomplete": "off"})
    visits = gym.visits.filter(source="token")
    earned = visits.aggregate(total=Sum("price", default=0))["total"]
    paid = gym.payouts.aggregate(total=Sum("amount", default=0))["total"]
    history = gym.payouts.select_related("recorded_by").order_by("-paid_at", "-pk")
    show_visits = request.GET.get("tab") == "visits" and not payment.is_bound
    if show_visits:
        history = visits.select_related("sport").order_by("-created_at", "-pk")
    return render(request, "platform_admin/gym_account.html", {
        "gym": gym, "bank": bank, "payment": payment, "earned": earned, "paid": paid,
        "balance": earned - paid, "visits": visits.count(),
        "show_visits": show_visits, "page_obj": Paginator(history, 25).get_page(request.GET.get("page")),
    })
