"""Actor-scoped platform account forms. Ordinary operators cannot create platform admins."""
from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils import timezone
from accounts.otp import normalize_phone
from rest_framework.exceptions import ValidationError as DRFValidationError
from .forms import UserEditForm, UserCreateForm
from .jalali import jalali, panel_date
from .image_validators import validate_upload_image, IMAGE_HELP

_DIGITS=str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩","01234567890123456789")

def normalize_digits(value):
    return str(value or "").translate(_DIGITS).strip()

def may_manage_platform_account(actor,target):
    # Platform staff are peers; only a superuser may change another platform
    # staff account. Ordinary user/customer/gym-owner records remain supported.
    return actor.is_superuser or not (target.is_staff or target.is_superuser)

class PanelBirthDateField(forms.DateField):
    def __init__(self,*args,**kwargs):
        kwargs.setdefault("required",False)
        kwargs.setdefault("label","تاریخ تولد")
        kwargs.setdefault("widget",forms.TextInput(attrs={"class":"form-control","dir":"ltr","placeholder":"۱۳۸۰/۰۱/۰۱","data-jdp":"true","autocomplete":"off"}))
        super().__init__(*args,**kwargs)
    def prepare_value(self,value):
        if hasattr(value,"year"): return jalali(value)
        return value
    def to_python(self,value):
        if value in self.empty_values:return None
        if isinstance(value,str):
            try:
                result=panel_date(normalize_digits(value))
                if not result:raise ValueError
            except (ValueError,TypeError,OverflowError):
                raise forms.ValidationError("تاریخ تولد معتبر (شمسی) وارد کنید.") from None
            if result.year < 1900:raise forms.ValidationError("تاریخ تولد نامعتبر است.")
            if result>timezone.localdate():raise forms.ValidationError("تاریخ تولد نمی‌تواند در آینده باشد.")
            return result
        return super().to_python(value)

class ActorFields:
    def __init__(self,*args,actor=None,**kwargs):
        self.actor=actor
        super().__init__(*args,**kwargs)
        self.fields["is_staff"].label="دسترسی ادمین پلتفرم"
        self.fields["is_staff"].help_text="فقط مدیر کل می‌تواند این دسترسی را تغییر دهد."
        self.fields["is_staff_user"].label="حساب باشگاه‌دار"
        self.fields["is_staff_user"].help_text="با دسترسی ادمین پلتفرم متفاوت است."
        if actor is not None and not actor.is_superuser:
            self.fields["is_staff"].disabled=True
        if self.instance.pk and actor is not None:
            if self.instance.pk == actor.pk:
                for key in ("is_staff","is_active"):
                    self.fields[key].disabled=True
            if not may_manage_platform_account(actor,self.instance):
                for f in self.fields.values():f.disabled=True
        self.fields["avatar"].help_text=IMAGE_HELP
        self.fields["phone_number"].max_length=25
        self.fields["phone_number"].widget.attrs["maxlength"]=25
        if self.is_bound and self.instance.pk:
            # Older clients omit these newly exposed optional fields.
            if "birth_date" not in self.data:self.fields["birth_date"].disabled=True
    def clean_phone_number(self):
        value=normalize_digits(self.cleaned_data.get("phone_number"))
        if not value:return None
        if self.instance.pk and value == self.instance.phone_number:return value
        try:return normalize_phone(value)
        except DRFValidationError:
            raise forms.ValidationError("شماره موبایل معتبر وارد کنید (مثال: 09123456789).") from None
    def clean_username(self):
        return (self.cleaned_data.get("username") or "").strip() or None
    def clean_avatar(self):
        file=self.cleaned_data.get("avatar")
        return validate_upload_image(file) if file else file
    def clean(self):
        data=super().clean()
        if not (data.get("phone_number") or data.get("username")):
            raise forms.ValidationError("حداقل موبایل یا نام کاربری لازم است.")
        if self.instance.pk and self.actor is not None and not may_manage_platform_account(self.actor,self.instance):
            raise forms.ValidationError("فقط مدیر کل می‌تواند حساب ادمین‌های پلتفرم را ویرایش کند.")
        return data

class SafeUserEditForm(ActorFields,UserEditForm):
    birth_date=PanelBirthDateField()
    class Meta(UserEditForm.Meta):
        fields=["full_name","phone_number","username","gender","birth_date","avatar","is_active","is_staff","is_staff_user"]
        widgets={**UserEditForm.Meta.widgets,"avatar":forms.ClearableFileInput(attrs={"class":"form-control","accept":"image/png,image/webp"})}

class SafeUserCreateForm(ActorFields,UserCreateForm):
    birth_date=PanelBirthDateField()
    password=forms.CharField(label="رمز عبور",widget=forms.PasswordInput(attrs={"class":"form-control","autocomplete":"new-password"}),min_length=8)
    class Meta(UserCreateForm.Meta):
        fields=["full_name","phone_number","username","gender","birth_date","avatar","is_active","is_staff","is_staff_user"]
        widgets={**UserCreateForm.Meta.widgets,"avatar":forms.ClearableFileInput(attrs={"class":"form-control","accept":"image/png,image/webp"})}
    def clean(self):
        data=super().clean()
        password=data.get("password")
        if password:
            candidate=self._meta.model(full_name=data.get("full_name") or "",username=data.get("username"),phone_number=data.get("phone_number"))
            try:validate_password(password,candidate)
            except ValidationError as exc:self.add_error("password",exc)
        return data
