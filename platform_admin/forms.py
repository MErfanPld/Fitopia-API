from django import forms
from django.contrib.auth import get_user_model

from gym.models import Gym
from subscriptions.models import Plan

User = get_user_model()


class LoginForm(forms.Form):
    username = forms.CharField(
        label="شماره موبایل یا نام کاربری",
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "0912... یا username", "dir": "ltr"}
        ),
    )
    password = forms.CharField(
        label="رمز عبور",
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "••••••••"}),
    )


class GymForm(forms.ModelForm):
    class Meta:
        model = Gym
        fields = [
            "name",
            "description",
            "address",
            "phone",
            "latitude",
            "longitude",
            "working_hours",
            "gender",
            "is_open",
            "is_popular",
            "popularity_score",
            "instagram",
            "telegram",
            "website",
            "whatsapp",
            "rules",
            "cover_image",
            "sports",
            "facilities",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "address": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "phone": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "latitude": forms.NumberInput(attrs={"class": "form-control", "step": "any"}),
            "longitude": forms.NumberInput(attrs={"class": "form-control", "step": "any"}),
            "working_hours": forms.TextInput(attrs={"class": "form-control"}),
            "gender": forms.Select(attrs={"class": "form-select"}),
            "is_open": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "is_popular": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "popularity_score": forms.NumberInput(attrs={"class": "form-control"}),
            "instagram": forms.URLInput(attrs={"class": "form-control", "dir": "ltr"}),
            "telegram": forms.URLInput(attrs={"class": "form-control", "dir": "ltr"}),
            "website": forms.URLInput(attrs={"class": "form-control", "dir": "ltr"}),
            "whatsapp": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "rules": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "cover_image": forms.ClearableFileInput(attrs={"class": "form-control"}),
            "sports": forms.SelectMultiple(attrs={"class": "form-select", "size": 6}),
            "facilities": forms.SelectMultiple(attrs={"class": "form-select", "size": 6}),
        }


class PlanForm(forms.ModelForm):
    class Meta:
        model = Plan
        fields = [
            "name",
            "description",
            "price",
            "duration_days",
            "token_count",
            "gyms",
            "is_active",
            "order",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "price": forms.NumberInput(attrs={"class": "form-control"}),
            "duration_days": forms.NumberInput(attrs={"class": "form-control"}),
            "token_count": forms.NumberInput(attrs={"class": "form-control"}),
            "gyms": forms.SelectMultiple(attrs={"class": "form-select", "size": 8}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "order": forms.NumberInput(attrs={"class": "form-control"}),
        }


class UserEditForm(forms.ModelForm):
    class Meta:
        model = User
        fields = [
            "full_name",
            "phone_number",
            "username",
            "gender",
            "is_active",
            "is_staff",
            "is_staff_user",
        ]
        widgets = {
            "full_name": forms.TextInput(attrs={"class": "form-control"}),
            "phone_number": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "username": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "gender": forms.TextInput(attrs={"class": "form-control"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "is_staff": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "is_staff_user": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class TicketReviewForm(forms.Form):
    admin_note = forms.CharField(
        label="یادداشت ادمین",
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}),
    )
    message = forms.CharField(
        label="پیام به باشگاه‌دار",
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2}),
    )
