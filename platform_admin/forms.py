from django import forms
from django.contrib.auth import get_user_model
from django.utils.text import slugify

from gym.models import Gym, GymCoach, GymFacility, Sport, SportCategory
from subscriptions.models import Plan

User = get_user_model()

_CTRL = {"class": "form-control"}
_SEL = {"class": "form-select"}
_CHK = {"class": "form-check-input"}


class LoginForm(forms.Form):
    username = forms.CharField(
        label="شماره موبایل یا نام کاربری",
        widget=forms.TextInput(
            attrs={**_CTRL, "placeholder": "0912... یا username", "dir": "ltr"}
        ),
    )
    password = forms.CharField(
        label="رمز عبور",
        widget=forms.PasswordInput(attrs={**_CTRL, "placeholder": "••••••••"}),
    )


class GymForm(forms.ModelForm):
    """
    فیلدهای اجباری هنگام افزودن باشگاه:
    نام، آدرس، عرض/طول جغرافیایی، ساعت کاری، جنسیت، تصویر اصلی، رشته ورزشی
    تماس: شماره ۱ اجباری؛ شماره ۲ اختیاری؛ یکی به‌عنوان پیش‌فرض تماس
    """

    class Meta:
        model = Gym
        fields = [
            "name", "description", "address",
            "phone", "phone_secondary", "primary_contact",
            "latitude", "longitude", "working_hours", "gender",
            "is_open", "is_popular", "popularity_score",
            "instagram", "telegram", "website", "whatsapp",
            "rules", "cover_image", "sports", "facilities",
        ]
        widgets = {
            "name": forms.TextInput(attrs={**_CTRL, "required": True}),
            "description": forms.Textarea(attrs={**_CTRL, "rows": 3}),
            "address": forms.Textarea(attrs={**_CTRL, "rows": 2, "required": True}),
            "phone": forms.TextInput(
                attrs={**_CTRL, "dir": "ltr", "required": True, "placeholder": "۰۹۱۲..."}
            ),
            "phone_secondary": forms.TextInput(
                attrs={**_CTRL, "dir": "ltr", "placeholder": "اختیاری"}
            ),
            "primary_contact": forms.Select(attrs=_SEL),
            "latitude": forms.NumberInput(attrs={**_CTRL, "step": "any", "required": True}),
            "longitude": forms.NumberInput(attrs={**_CTRL, "step": "any", "required": True}),
            "working_hours": forms.TextInput(
                attrs={**_CTRL, "required": True, "placeholder": "مثلاً ۰۸:۰۰–۲۲:۰۰"}
            ),
            "gender": forms.Select(attrs={**_SEL, "required": True}),
            "is_open": forms.CheckboxInput(attrs=_CHK),
            "is_popular": forms.CheckboxInput(attrs=_CHK),
            "popularity_score": forms.NumberInput(attrs=_CTRL),
            "instagram": forms.URLInput(attrs={**_CTRL, "dir": "ltr"}),
            "telegram": forms.URLInput(attrs={**_CTRL, "dir": "ltr"}),
            "website": forms.URLInput(attrs={**_CTRL, "dir": "ltr"}),
            "whatsapp": forms.TextInput(attrs={**_CTRL, "dir": "ltr"}),
            "rules": forms.Textarea(attrs={**_CTRL, "rows": 3}),
            "cover_image": forms.ClearableFileInput(attrs=_CTRL),
            "sports": forms.SelectMultiple(attrs={**_SEL, "size": 6, "required": True}),
            "facilities": forms.SelectMultiple(attrs={**_SEL, "size": 6}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        is_create = self.instance.pk is None

        required_fields = [
            "name",
            "address",
            "phone",
            "latitude",
            "longitude",
            "working_hours",
            "gender",
            "sports",
        ]
        for name in required_fields:
            self.fields[name].required = True

        self.fields["phone_secondary"].required = False
        self.fields["primary_contact"].required = True

        self.fields["cover_image"].required = is_create or not bool(
            getattr(self.instance, "cover_image", None)
        )

        self.fields["name"].label = "نام باشگاه *"
        self.fields["address"].label = "آدرس *"
        self.fields["phone"].label = "شماره تماس ۱ *"
        self.fields["phone_secondary"].label = "شماره تماس ۲"
        self.fields["primary_contact"].label = "شماره پیش‌فرض برای تماس *"
        self.fields["latitude"].label = "عرض جغرافیایی *"
        self.fields["longitude"].label = "طول جغرافیایی *"
        self.fields["working_hours"].label = "ساعات کاری *"
        self.fields["gender"].label = "جنسیت باشگاه *"
        self.fields["cover_image"].label = (
            "تصویر اصلی باشگاه *" if self.fields["cover_image"].required else "تصویر اصلی باشگاه"
        )
        self.fields["sports"].label = "رشته‌های ورزشی *"

        self.fields["gender"].empty_label = None
        self.fields["primary_contact"].empty_label = None

    def clean_name(self):
        name = (self.cleaned_data.get("name") or "").strip()
        if not name:
            raise forms.ValidationError("نام باشگاه اجباری است.")
        return name

    def clean_address(self):
        address = (self.cleaned_data.get("address") or "").strip()
        if not address:
            raise forms.ValidationError("آدرس اجباری است.")
        return address

    def clean_phone(self):
        phone = (self.cleaned_data.get("phone") or "").strip()
        if not phone:
            raise forms.ValidationError("شماره تماس ۱ اجباری است.")
        return phone

    def clean_phone_secondary(self):
        return (self.cleaned_data.get("phone_secondary") or "").strip()

    def clean_working_hours(self):
        hours = (self.cleaned_data.get("working_hours") or "").strip()
        if not hours:
            raise forms.ValidationError("ساعات کاری اجباری است.")
        return hours

    def clean_latitude(self):
        lat = self.cleaned_data.get("latitude")
        if lat is None:
            raise forms.ValidationError("عرض جغرافیایی اجباری است.")
        if not (-90 <= float(lat) <= 90):
            raise forms.ValidationError("عرض جغرافیایی باید بین -۹۰ و ۹۰ باشد.")
        return lat

    def clean_longitude(self):
        lng = self.cleaned_data.get("longitude")
        if lng is None:
            raise forms.ValidationError("طول جغرافیایی اجباری است.")
        if not (-180 <= float(lng) <= 180):
            raise forms.ValidationError("طول جغرافیایی باید بین -۱۸۰ و ۱۸۰ باشد.")
        return lng

    def clean_gender(self):
        gender = self.cleaned_data.get("gender")
        if not gender:
            raise forms.ValidationError("جنسیت باشگاه اجباری است.")
        valid = {c[0] for c in Gym.GENDER_CHOICES}
        if gender not in valid:
            raise forms.ValidationError("مقدار جنسیت نامعتبر است (women | men | both).")
        return gender

    def clean_cover_image(self):
        image = self.cleaned_data.get("cover_image")
        if self.fields["cover_image"].required and not image:
            raise forms.ValidationError("تصویر اصلی باشگاه اجباری است.")
        return image

    def clean_sports(self):
        sports = self.cleaned_data.get("sports")
        if not sports or len(sports) == 0:
            raise forms.ValidationError("حداقل یک رشته ورزشی باید انتخاب شود.")
        return sports

    def clean(self):
        cleaned = super().clean()
        primary = cleaned.get("primary_contact") or Gym.PRIMARY_CONTACT_PHONE
        secondary = cleaned.get("phone_secondary") or ""
        if primary == Gym.PRIMARY_CONTACT_SECONDARY and not secondary:
            self.add_error(
                "primary_contact",
                "برای انتخاب شماره ۲ به‌عنوان پیش‌فرض، ابتدا شماره تماس ۲ را وارد کنید.",
            )
        return cleaned


class PlanForm(forms.ModelForm):
    class Meta:
        model = Plan
        fields = [
            "name", "description", "price", "duration_days",
            "token_count", "gyms", "is_active", "order",
        ]
        widgets = {
            "name": forms.TextInput(attrs=_CTRL),
            "description": forms.Textarea(attrs={**_CTRL, "rows": 3}),
            "price": forms.NumberInput(attrs=_CTRL),
            "duration_days": forms.NumberInput(attrs=_CTRL),
            "token_count": forms.NumberInput(attrs=_CTRL),
            "gyms": forms.SelectMultiple(attrs={**_SEL, "size": 8}),
            "is_active": forms.CheckboxInput(attrs=_CHK),
            "order": forms.NumberInput(attrs=_CTRL),
        }


class UserEditForm(forms.ModelForm):
    class Meta:
        model = User
        fields = [
            "full_name", "phone_number", "username", "gender",
            "is_active", "is_staff", "is_staff_user",
        ]
        widgets = {
            "full_name": forms.TextInput(attrs=_CTRL),
            "phone_number": forms.TextInput(attrs={**_CTRL, "dir": "ltr"}),
            "username": forms.TextInput(attrs={**_CTRL, "dir": "ltr"}),
            "gender": forms.Select(attrs=_SEL),
            "is_active": forms.CheckboxInput(attrs=_CHK),
            "is_staff": forms.CheckboxInput(attrs=_CHK),
            "is_staff_user": forms.CheckboxInput(attrs=_CHK),
        }


class UserCreateForm(forms.ModelForm):
    password = forms.CharField(
        label="رمز عبور",
        widget=forms.PasswordInput(attrs=_CTRL),
        min_length=6,
    )

    class Meta:
        model = User
        fields = [
            "full_name", "phone_number", "username", "gender",
            "is_active", "is_staff", "is_staff_user",
        ]
        widgets = {
            "full_name": forms.TextInput(attrs=_CTRL),
            "phone_number": forms.TextInput(attrs={**_CTRL, "dir": "ltr"}),
            "username": forms.TextInput(attrs={**_CTRL, "dir": "ltr"}),
            "gender": forms.Select(attrs=_SEL),
            "is_active": forms.CheckboxInput(attrs=_CHK),
            "is_staff": forms.CheckboxInput(attrs=_CHK),
            "is_staff_user": forms.CheckboxInput(attrs=_CHK),
        }

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("phone_number") and not cleaned.get("username"):
            raise forms.ValidationError("حداقل یکی از موبایل یا نام کاربری لازم است.")
        if not cleaned.get("gender"):
            raise forms.ValidationError({"gender": "جنسیت اجباری است."})
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
        return user


class TicketReviewForm(forms.Form):
    admin_note = forms.CharField(
        label="یادداشت ادمین",
        required=False,
        widget=forms.Textarea(attrs={**_CTRL, "rows": 3}),
    )
    message = forms.CharField(
        label="پیام به باشگاه‌دار",
        required=False,
        widget=forms.Textarea(attrs={**_CTRL, "rows": 2}),
    )


class FacilityForm(forms.ModelForm):
    class Meta:
        model = GymFacility
        fields = ["title"]
        widgets = {"title": forms.TextInput(attrs=_CTRL)}


class SportCategoryForm(forms.ModelForm):
    class Meta:
        model = SportCategory
        fields = ["title", "slug"]
        widgets = {
            "title": forms.TextInput(attrs=_CTRL),
            "slug": forms.TextInput(attrs={**_CTRL, "dir": "ltr"}),
        }

    def clean_slug(self):
        slug = self.cleaned_data.get("slug") or ""
        title = self.cleaned_data.get("title") or ""
        if not slug and title:
            slug = slugify(title, allow_unicode=True)
        return slug


class SportForm(forms.ModelForm):
    class Meta:
        model = Sport
        fields = ["category", "name"]
        widgets = {
            "category": forms.Select(attrs=_SEL),
            "name": forms.TextInput(attrs=_CTRL),
        }


class CoachForm(forms.ModelForm):
    class Meta:
        model = GymCoach
        fields = [
            "gym", "user", "full_name", "specialty", "bio",
            "image", "sports", "is_active",
        ]
        widgets = {
            "gym": forms.Select(attrs=_SEL),
            "user": forms.Select(attrs=_SEL),
            "full_name": forms.TextInput(attrs=_CTRL),
            "specialty": forms.TextInput(attrs=_CTRL),
            "bio": forms.Textarea(attrs={**_CTRL, "rows": 3}),
            "image": forms.ClearableFileInput(attrs=_CTRL),
            "sports": forms.SelectMultiple(attrs={**_SEL, "size": 6}),
            "is_active": forms.CheckboxInput(attrs=_CHK),
        }
