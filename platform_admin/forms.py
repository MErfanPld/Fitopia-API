from django import forms
from django.contrib.auth import get_user_model
from django.utils.text import slugify

from gym.models import Gym, GymCoach, GymFacility, GymPeakWindow, Sport, SportCategory
from subscriptions.models import Plan

from .geo_utils import parse_lat_lng
from .image_validators import IMAGE_HELP, validate_upload_image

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


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault(
            "widget",
            MultipleFileInput(
                attrs={**_CTRL, "multiple": True, "accept": "image/png,image/webp"}
            ),
        )
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single = forms.FileField.clean
        if not data and initial:
            return initial
        if isinstance(data, (list, tuple)):
            result = []
            for d in data:
                f = single(self, d, initial)
                if f:
                    validate_upload_image(f)
                    result.append(f)
            return result
        f = single(self, data, initial) if data else None
        if f:
            validate_upload_image(f)
        return [f] if f else []


class GymForm(forms.ModelForm):
    location_input = forms.CharField(
        required=False,
        label="موقعیت روی نقشه (لینک یا مختصات)",
        help_text="لینک گوگل‌مپ یا نشان را paste کنید؛ یا بنویسید: 35.6892, 51.3890",
        widget=forms.TextInput(
            attrs={
                **_CTRL,
                "dir": "ltr",
                "id": "id_location_input",
                "placeholder": "https://maps.google.com/... یا https://neshan.org/...",
            }
        ),
    )
    new_sports = forms.CharField(
        required=False,
        label="رشته‌های جدید (با کاما جدا کنید)",
        help_text="اگر در لیست نبود، اینجا بنویسید؛ با اولین دسته‌بندی ساخته می‌شود",
        widget=forms.TextInput(attrs={**_CTRL, "placeholder": "مثلاً یوگا, پیلاتس"}),
    )
    new_facilities = forms.CharField(
        required=False,
        label="امکانات جدید (با کاما جدا کنید)",
        help_text="اگر در لیست نبود، اینجا بنویسید",
        widget=forms.TextInput(attrs={**_CTRL, "placeholder": "مثلاً سونا, پارکینگ"}),
    )
    gallery_images = MultipleFileField(
        required=False,
        label="آلبوم تصاویر باشگاه",
        help_text=IMAGE_HELP + " — چند فایل مجاز",
    )
    peak_start = forms.TimeField(
        required=False,
        label="شروع ساعت شلوغی (peak)",
        widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}),
    )
    peak_end = forms.TimeField(
        required=False,
        label="پایان ساعت شلوغی (peak)",
        widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}),
    )
    peak_weekday = forms.TypedChoiceField(
        required=False,
        coerce=lambda v: int(v) if v != "" and v is not None else None,
        empty_value=None,
        choices=[("", "همه روزها")] + list(GymPeakWindow.WEEKDAY_CHOICES),
        label="روز بازه شلوغی",
        widget=forms.Select(attrs=_SEL),
    )

    class Meta:
        model = Gym
        fields = [
            "name", "description", "address",
            "phone", "phone_secondary", "primary_contact",
            "latitude", "longitude", "working_hours", "gender",
            "agreed_visit_price", "off_peak_percent",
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
            "latitude": forms.NumberInput(
                attrs={**_CTRL, "step": "any", "id": "id_latitude", "readonly": False}
            ),
            "longitude": forms.NumberInput(
                attrs={**_CTRL, "step": "any", "id": "id_longitude", "readonly": False}
            ),
            "working_hours": forms.TextInput(
                attrs={**_CTRL, "required": True, "placeholder": "مثلاً ۰۸:۰۰–۲۲:۰۰"}
            ),
            "gender": forms.Select(attrs={**_SEL, "required": True}),
            "agreed_visit_price": forms.NumberInput(attrs={**_CTRL, "min": 0}),
            "off_peak_percent": forms.NumberInput(attrs={**_CTRL, "min": 0, "max": 100}),
            "is_open": forms.CheckboxInput(attrs=_CHK),
            "is_popular": forms.CheckboxInput(attrs=_CHK),
            "popularity_score": forms.NumberInput(attrs=_CTRL),
            "instagram": forms.URLInput(attrs={**_CTRL, "dir": "ltr"}),
            "telegram": forms.URLInput(attrs={**_CTRL, "dir": "ltr"}),
            "website": forms.URLInput(attrs={**_CTRL, "dir": "ltr"}),
            "whatsapp": forms.TextInput(attrs={**_CTRL, "dir": "ltr"}),
            "rules": forms.Textarea(attrs={**_CTRL, "rows": 3}),
            "cover_image": forms.ClearableFileInput(
                attrs={**_CTRL, "accept": "image/png,image/webp"}
            ),
            "sports": forms.SelectMultiple(attrs={**_SEL, "size": 6}),
            "facilities": forms.SelectMultiple(attrs={**_SEL, "size": 6}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        is_create = self.instance.pk is None

        required_fields = [
            "name", "address", "phone", "working_hours", "gender",
        ]
        for name in required_fields:
            self.fields[name].required = True

        # lat/lng از location_input یا دستی
        self.fields["latitude"].required = False
        self.fields["longitude"].required = False
        self.fields["sports"].required = False
        self.fields["phone_secondary"].required = False
        self.fields["primary_contact"].required = True
        self.fields["cover_image"].required = is_create or not bool(
            getattr(self.instance, "cover_image", None)
        )
        self.fields["cover_image"].help_text = IMAGE_HELP

        self.fields["name"].label = "نام باشگاه *"
        self.fields["address"].label = "آدرس *"
        self.fields["phone"].label = "شماره تماس ۱ *"
        self.fields["phone_secondary"].label = "شماره تماس ۲"
        self.fields["primary_contact"].label = "شماره پیش‌فرض برای تماس *"
        self.fields["latitude"].label = "عرض جغرافیایی (lat)"
        self.fields["longitude"].label = "طول جغرافیایی (lng)"
        self.fields["working_hours"].label = "ساعات کاری *"
        self.fields["gender"].label = "جنسیت باشگاه *"
        self.fields["agreed_visit_price"].label = "قیمت توافقی هر ورود — peak ۱۰۰٪ (تومان)"
        self.fields["off_peak_percent"].label = "درصد قیمت زمان خلوت (off-peak)"
        self.fields["cover_image"].label = (
            "تصویر اصلی باشگاه *" if self.fields["cover_image"].required else "تصویر اصلی باشگاه"
        )
        self.fields["sports"].label = "رشته‌های ورزشی (انتخاب از لیست)"

        self.fields["gender"].empty_label = None
        self.fields["primary_contact"].empty_label = None

        if self.instance.pk and self.instance.latitude and self.instance.longitude:
            self.fields["location_input"].initial = (
                f"{self.instance.latitude}, {self.instance.longitude}"
            )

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

    def clean_cover_image(self):
        image = self.cleaned_data.get("cover_image")
        if self.fields["cover_image"].required and not image:
            raise forms.ValidationError("تصویر اصلی باشگاه اجباری است.")
        if image:
            validate_upload_image(image)
        return image

    def clean_off_peak_percent(self):
        pct = self.cleaned_data.get("off_peak_percent")
        if pct is None:
            return 70
        if pct < 0 or pct > 100:
            raise forms.ValidationError("درصد باید بین ۰ تا ۱۰۰ باشد.")
        return pct

    def clean(self):
        cleaned = super().clean()

        loc = (cleaned.get("location_input") or "").strip()
        lat = cleaned.get("latitude")
        lng = cleaned.get("longitude")

        if loc:
            parsed = parse_lat_lng(loc)
            if not parsed:
                self.add_error(
                    "location_input",
                    "مختصات از لینک استخراج نشد. لینک کامل گوگل‌مپ/نشان یا «lat, lng» وارد کنید.",
                )
            else:
                cleaned["latitude"], cleaned["longitude"] = parsed
                lat, lng = parsed

        if lat is None or lng is None:
            self.add_error(
                "location_input",
                "موقعیت اجباری است: لینک نقشه را paste کنید یا lat و lng را پر کنید.",
            )
        else:
            if not (-90 <= float(lat) <= 90):
                self.add_error("latitude", "عرض جغرافیایی باید بین -۹۰ و ۹۰ باشد.")
            if not (-180 <= float(lng) <= 180):
                self.add_error("longitude", "طول جغرافیایی باید بین -۱۸۰ و ۱۸۰ باشد.")

        primary = cleaned.get("primary_contact") or Gym.PRIMARY_CONTACT_PHONE
        secondary = cleaned.get("phone_secondary") or ""
        if primary == Gym.PRIMARY_CONTACT_SECONDARY and not secondary:
            self.add_error(
                "primary_contact",
                "برای انتخاب شماره ۲ به‌عنوان پیش‌فرض، ابتدا شماره تماس ۲ را وارد کنید.",
            )

        sports = cleaned.get("sports")
        new_sports = (cleaned.get("new_sports") or "").strip()
        if (not sports or len(sports) == 0) and not new_sports:
            self.add_error(
                "sports",
                "حداقل یک رشته از لیست انتخاب کنید یا در فیلد «رشته‌های جدید» بنویسید.",
            )

        ps, pe = cleaned.get("peak_start"), cleaned.get("peak_end")
        if (ps and not pe) or (pe and not ps):
            self.add_error("peak_end", "شروع و پایان peak هر دو لازم‌اند.")
        return cleaned

    def _create_inline_sports(self):
        raw = (self.cleaned_data.get("new_sports") or "").strip()
        if not raw:
            return []
        category = SportCategory.objects.order_by("id").first()
        if not category:
            category = SportCategory.objects.create(
                title="عمومی", slug="general"
            )
        created = []
        for part in raw.split(","):
            name = part.strip()
            if not name:
                continue
            sport, _ = Sport.objects.get_or_create(
                name=name, defaults={"category": category}
            )
            if sport.category_id is None:
                sport.category = category
                sport.save(update_fields=["category"])
            created.append(sport)
        return created

    def _create_inline_facilities(self):
        raw = (self.cleaned_data.get("new_facilities") or "").strip()
        if not raw:
            return []
        created = []
        for part in raw.split(","):
            title = part.strip()
            if not title:
                continue
            fac, _ = GymFacility.objects.get_or_create(title=title)
            created.append(fac)
        return created

    def save(self, commit=True):
        gym = super().save(commit=False)
        lat = self.cleaned_data.get("latitude")
        lng = self.cleaned_data.get("longitude")
        if lat is not None:
            gym.latitude = lat
        if lng is not None:
            gym.longitude = lng
        if commit:
            gym.save()
            self.save_m2m()

            sports = list(self.cleaned_data.get("sports") or [])
            sports.extend(self._create_inline_sports())
            if sports:
                gym.sports.set(sports)

            facilities = list(self.cleaned_data.get("facilities") or [])
            facilities.extend(self._create_inline_facilities())
            if facilities:
                gym.facilities.set(facilities)

            peak_start = self.cleaned_data.get("peak_start")
            peak_end = self.cleaned_data.get("peak_end")
            if peak_start and peak_end:
                GymPeakWindow.objects.create(
                    gym=gym,
                    start_time=peak_start,
                    end_time=peak_end,
                    weekday=self.cleaned_data.get("peak_weekday"),
                    label="peak",
                )
        return gym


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
            "image": forms.ClearableFileInput(
                attrs={**_CTRL, "accept": "image/png,image/webp"}
            ),
            "sports": forms.SelectMultiple(attrs={**_SEL, "size": 6}),
            "is_active": forms.CheckboxInput(attrs=_CHK),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["image"].help_text = IMAGE_HELP

    def clean_image(self):
        image = self.cleaned_data.get("image")
        if image:
            validate_upload_image(image)
        return image
