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
    class Meta:
        model = Gym
        fields = [
            "name", "description", "address", "phone",
            "latitude", "longitude", "working_hours", "gender",
            "is_open", "is_popular", "popularity_score",
            "instagram", "telegram", "website", "whatsapp",
            "rules", "cover_image", "sports", "facilities",
        ]
        widgets = {
            "name": forms.TextInput(attrs=_CTRL),
            "description": forms.Textarea(attrs={**_CTRL, "rows": 3}),
            "address": forms.Textarea(attrs={**_CTRL, "rows": 2}),
            "phone": forms.TextInput(attrs={**_CTRL, "dir": "ltr"}),
            "latitude": forms.NumberInput(attrs={**_CTRL, "step": "any"}),
            "longitude": forms.NumberInput(attrs={**_CTRL, "step": "any"}),
            "working_hours": forms.TextInput(attrs=_CTRL),
            "gender": forms.Select(attrs=_SEL),
            "is_open": forms.CheckboxInput(attrs=_CHK),
            "is_popular": forms.CheckboxInput(attrs=_CHK),
            "popularity_score": forms.NumberInput(attrs=_CTRL),
            "instagram": forms.URLInput(attrs={**_CTRL, "dir": "ltr"}),
            "telegram": forms.URLInput(attrs={**_CTRL, "dir": "ltr"}),
            "website": forms.URLInput(attrs={**_CTRL, "dir": "ltr"}),
            "whatsapp": forms.TextInput(attrs={**_CTRL, "dir": "ltr"}),
            "rules": forms.Textarea(attrs={**_CTRL, "rows": 3}),
            "cover_image": forms.ClearableFileInput(attrs=_CTRL),
            "sports": forms.SelectMultiple(attrs={**_SEL, "size": 6}),
            "facilities": forms.SelectMultiple(attrs={**_SEL, "size": 6}),
        }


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
