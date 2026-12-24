from django import forms
from django.contrib.auth import get_user_model
from django.utils.text import slugify

from gym.models import Gym, GymCoach, GymFacility, GymPeakWindow, GymDayHours, Sport, SportCategory
from gym_panel.models import GymStaffAccess
from subscriptions.models import Plan
from coach_panel.models import CoachPlan
from subscriptions.plan_forms import PlanAccessForm

from .geo_utils import parse_lat_lng
from .image_validators import IMAGE_HELP, validate_upload_image

User = get_user_model()

_CTRL = {"class": "form-control"}
_SEL = {"class": "form-select"}
_CHK = {"class": "form-check-input"}

COACH_FEATURE_CHOICES = [
    ("برنامهٔ تمرینی", "برنامهٔ تمرینی"),
    ("برنامهٔ غذایی و مکمل", "برنامهٔ غذایی و مکمل"),
    ("کتابخانهٔ حرکات", "کتابخانهٔ حرکات"),
    ("مدیریت مالی", "مدیریت مالی"),
    ("گفتگو با شاگردان", "گفتگو با شاگردان"),
    ("درخواست‌های مربیگری", "درخواست‌های مربیگری"),
    ("پروفایل عمومی مربی", "پروفایل عمومی مربی"),
    ("گزارش عملکرد شاگرد", "گزارش عملکرد شاگرد"),
    ("جلسات و برنامه زمانی", "جلسات و برنامه زمانی"),
    ("عکس پیشرفت و رکوردها", "عکس پیشرفت و رکوردها"),
]


class CoachPlanForm(forms.ModelForm):
    features = forms.MultipleChoiceField(
        label="ویژگی‌های پلن", choices=COACH_FEATURE_CHOICES,
        widget=forms.CheckboxSelectMultiple, required=False,
    )

    class Meta:
        model = CoachPlan
        fields = ("name", "code", "description", "price", "duration_days", "student_limit", "features", "is_active", "sort_order")
        widgets = {
            "name": forms.TextInput(attrs=_CTRL),
            "code": forms.TextInput(attrs=_CTRL),
            "description": forms.TextInput(attrs=_CTRL),
            "price": forms.NumberInput(attrs=_CTRL),
            "duration_days": forms.NumberInput(attrs=_CTRL),
            "student_limit": forms.NumberInput(attrs=_CTRL),
            "sort_order": forms.NumberInput(attrs=_CTRL),
            "is_active": forms.CheckboxInput(attrs=_CHK),
        }

    def clean(self):
        data = super().clean()
        if self.instance.is_free:
            data.update(price=0, student_limit=2, is_active=True)
            data["features"] = [label for label, _ in COACH_FEATURE_CHOICES]
        else:
            if data.get("is_active") and not data.get("price"):
                self.add_error("price", "برای فعال‌کردن پلن پولی، قیمت را وارد کنید.")
            if data.get("student_limit") is not None and 0 < data["student_limit"] <= 2:
                self.add_error("student_limit", "سقف پلن پولی باید بیش از ۲ شاگرد یا نامحدود باشد.")
            if data.get("is_active") and not data.get("features"):
                self.add_error("features", "حداقل یک ویژگی انتخاب کنید.")
        return data

# ترتیب نمایش رایج ایران: شنبه تا جمعه
WEEKDAY_FA = [
    ("6", "شنبه"),
    ("0", "یکشنبه"),
    ("1", "دوشنبه"),
    ("2", "سه‌شنبه"),
    ("3", "چهارشنبه"),
    ("4", "پنجشنبه"),
    ("5", "جمعه"),
]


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


def _format_working_hours(days, open_t, close_t):
    """ساخت متن فارسی ساعات کاری از روزها + ساعت."""
    if not open_t or not close_t:
        return ""
    day_map = dict(WEEKDAY_FA)
    labels = [day_map.get(str(d), str(d)) for d in days]
    if not labels:
        day_part = "همه روزها"
    elif len(labels) == 7:
        day_part = "همه روزها"
    elif labels == ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه"]:
        day_part = "شنبه تا چهارشنبه"
    elif labels == ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه"]:
        day_part = "شنبه تا پنجشنبه"
    else:
        day_part = "، ".join(labels)
    ot = open_t.strftime("%H:%M")
    ct = close_t.strftime("%H:%M")
    return f"{day_part} از {ot} تا {ct}"


class GymForm(forms.ModelForm):
    def clean_popularity_score(self):
        v = self.cleaned_data.get("popularity_score")
        if v is None:  # فیلد ارسال نشده: مقدار قبلی (ویرایش) یا ۰ (ساخت)
            return (self.instance.popularity_score if self.instance and self.instance.pk else 0) or 0
        return v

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
    work_days = forms.MultipleChoiceField(
        required=False,
        label="روزهای کاری",
        choices=WEEKDAY_FA,
        widget=forms.CheckboxSelectMultiple,
        help_text="روزهای باز بودن باشگاه (فارسی)",
    )
    work_open_time = forms.TimeField(
        required=False,
        label="ساعت شروع کار",
        widget=forms.TimeInput(attrs={**_CTRL, "type": "time", "dir": "ltr"}),
        help_text="مثلاً ۰۸:۰۰",
    )
    work_close_time = forms.TimeField(
        required=False,
        label="ساعت پایان کار",
        widget=forms.TimeInput(attrs={**_CTRL, "type": "time", "dir": "ltr"}),
        help_text="مثلاً ۲۲:۰۰",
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
    men_off_peak_start_1 = forms.TimeField(required=False, label="شروع کم‌تردد 1 آقایان", widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}))
    men_off_peak_end_1 = forms.TimeField(required=False, label="پایان کم‌تردد 1 آقایان", widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}))
    men_off_peak_start_2 = forms.TimeField(required=False, label="شروع کم‌تردد 2 آقایان", widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}))
    men_off_peak_end_2 = forms.TimeField(required=False, label="پایان کم‌تردد 2 آقایان", widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}))
    women_off_peak_start_1 = forms.TimeField(required=False, label="شروع کم‌تردد 1 بانوان", widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}))
    women_off_peak_end_1 = forms.TimeField(required=False, label="پایان کم‌تردد 1 بانوان", widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}))
    women_off_peak_start_2 = forms.TimeField(required=False, label="شروع کم‌تردد 2 بانوان", widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}))
    women_off_peak_end_2 = forms.TimeField(required=False, label="پایان کم‌تردد 2 بانوان", widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}))
    men_open_time = forms.TimeField(required=False, label="شروع آقایان", widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}))
    men_close_time = forms.TimeField(required=False, label="پایان آقایان", widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}))
    women_open_time = forms.TimeField(required=False, label="شروع بانوان", widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}))
    women_close_time = forms.TimeField(required=False, label="پایان بانوان", widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}))

    special_day = forms.ChoiceField(required=False, choices=[("", "انتخاب روز")] + [(str(k), v) for k, v in GymDayHours._meta.get_field("weekday").choices], label="روز با ساعت متفاوت", widget=forms.Select(attrs=_SEL))
    special_gender = forms.ChoiceField(required=False, choices=[("male", "آقایان"), ("female", "بانوان")], label="گروه", widget=forms.Select(attrs=_SEL))
    special_open_time = forms.TimeField(required=False, label="شروع این روز", widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}))
    special_close_time = forms.TimeField(required=False, label="پایان این روز", widget=forms.TimeInput(attrs={**_CTRL, "type": "time"}))

    # ── کارمند جدید در همان فرم ──
    staff_full_name = forms.CharField(
        required=False,
        label="نام کارمند",
        widget=forms.TextInput(attrs={**_CTRL, "placeholder": "نام و نام خانوادگی"}),
    )
    staff_phone = forms.CharField(
        required=False,
        label="موبایل کارمند",
        widget=forms.TextInput(
            attrs={**_CTRL, "dir": "ltr", "placeholder": "0912..."}
        ),
    )
    staff_username = forms.CharField(
        required=False,
        label="نام کاربری (اختیاری)",
        widget=forms.TextInput(attrs={**_CTRL, "dir": "ltr"}),
    )
    staff_password = forms.CharField(
        required=False,
        label="رمز عبور کارمند",
        widget=forms.PasswordInput(attrs={**_CTRL, "placeholder": "حداقل ۶ کاراکتر"}),
        min_length=6,
    )
    staff_role = forms.ChoiceField(
        required=False,
        label="نقش",
        choices=[("", "— انتخاب نقش —")] + list(GymStaffAccess.ROLE_CHOICES),
        widget=forms.Select(attrs=_SEL),
    )
    staff_gender = forms.ChoiceField(
        required=False,
        label="جنسیت کارمند",
        choices=[("", "—"), ("male", "مرد"), ("female", "زن")],
        widget=forms.Select(attrs=_SEL),
    )

    class Meta:
        model = Gym
        fields = [
            "name", "description", "address",
            "phone", "phone_secondary", "primary_contact",
            "latitude", "longitude", "working_hours", "gender",
            "men_visit_price", "men_off_peak_price", "men_off_peak_price_2", "women_visit_price", "women_off_peak_price", "women_off_peak_price_2", "men_open_time", "men_close_time", "women_open_time", "women_close_time",
            "is_open", "is_popular", "popularity_score",
            "instagram", "telegram", "website", "whatsapp",
            "rules", "cover_image", "sports", "facilities",
        ]
        widgets = {
            "name": forms.TextInput(attrs={**_CTRL, "required": True}),
            "description": forms.Textarea(
                attrs={
                    **_CTRL,
                    "rows": 3,
                    "placeholder": "توضیحات تکمیلی، استثنائات ساعات کاری و …",
                }
            ),
            "address": forms.Textarea(attrs={**_CTRL, "rows": 2, "required": True}),
            "phone": forms.TextInput(
                attrs={**_CTRL, "dir": "ltr", "required": True, "placeholder": "۰۹۱۲..."}
            ),
            "phone_secondary": forms.TextInput(
                attrs={**_CTRL, "dir": "ltr", "placeholder": "اختیاری"}
            ),
            "primary_contact": forms.Select(attrs=_SEL),
            "latitude": forms.NumberInput(
                attrs={**_CTRL, "step": "any", "id": "id_latitude"}
            ),
            "longitude": forms.NumberInput(
                attrs={**_CTRL, "step": "any", "id": "id_longitude"}
            ),
            "working_hours": forms.TextInput(
                attrs={
                    **_CTRL,
                    "readonly": True,
                    "placeholder": "خودکار از روزها و ساعت پر می‌شود",
                }
            ),
            "gender": forms.Select(attrs={**_SEL, "required": True}),
            "men_visit_price": forms.NumberInput(attrs={**_CTRL, "min": 0}),
            "women_visit_price": forms.NumberInput(attrs={**_CTRL, "min": 0}),
            "men_off_peak_price": forms.NumberInput(attrs={**_CTRL, "min": 0}),
            "women_off_peak_price": forms.NumberInput(attrs={**_CTRL, "min": 0}),
            "men_off_peak_price_2": forms.NumberInput(attrs={**_CTRL, "min": 0}),
            "women_off_peak_price_2": forms.NumberInput(attrs={**_CTRL, "min": 0}),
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
            "sports": forms.CheckboxSelectMultiple(),
            "facilities": forms.CheckboxSelectMultiple(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # popularity_score در قالب فرم رندر نمی‌شود؛ نباید اجباری باشد (وگرنه فرم همیشه نامعتبر و باشگاه ساخته نمی‌شود)
        self.fields["popularity_score"].required = False
        is_create = self.instance.pk is None
        for field in self.fields.values():
            if isinstance(field.widget, forms.TimeInput):
                field.widget.format = "%H:%M"

        for name in ["name", "address", "phone", "working_hours", "gender"]:
            if name in self.fields:
                self.fields[name].required = name != "working_hours"

        self.fields["latitude"].required = False
        self.fields["longitude"].required = False
        self.fields["sports"].required = False
        for key in ("men_visit_price", "women_visit_price", "men_off_peak_price", "women_off_peak_price", "men_off_peak_price_2", "women_off_peak_price_2"):
            self.fields[key].required = False
            self.fields[key].widget.attrs.update({"class": "form-control", "min": 0})
        self.fields["phone_secondary"].required = False
        self.fields["primary_contact"].required = True
        self.fields["cover_image"].required = is_create
        self.fields["cover_image"].help_text = IMAGE_HELP
        self.fields["description"].label = "توضیحات (فارسی)"
        self.fields["description"].help_text = (
            "جزئیات بیشتر، استثنائات ساعات کاری، تعطیلات و نکات را اینجا بنویسید"
        )

        self.fields["name"].label = "نام باشگاه *"
        self.fields["address"].label = "آدرس *"
        self.fields["phone"].label = "شماره تماس ۱ *"
        self.fields["phone_secondary"].label = "شماره تماس ۲"
        self.fields["primary_contact"].label = "شماره پیش‌فرض برای تماس *"
        self.fields["latitude"].label = "عرض جغرافیایی (lat)"
        self.fields["longitude"].label = "طول جغرافیایی (lng)"
        self.fields["working_hours"].label = "ساعات کاری (متن نهایی)"
        self.fields["gender"].label = "جنسیت باشگاه *"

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

        # پیش‌فرض روزهای کاری: شنبه تا پنجشنبه؛ در ویرایش از مقادیر ذخیره‌شده (یا متن قدیمی) پر می‌شود
        if not self.is_bound and self.instance.pk:
            for win in self.instance.peak_windows.filter(weekday__isnull=True):
                gender = "women" if win.gender == "female" else "men"
                if win.slot in (1, 2):
                    self.fields[f"{gender}_off_peak_start_{win.slot}"].initial = win.start_time
                    self.fields[f"{gender}_off_peak_end_{win.slot}"].initial = win.end_time
        if not self.is_bound:
            sched = self.instance.working_schedule() if self.instance.pk else None
            if sched:
                self.fields["work_days"].initial = sorted(sched[0])
                if self.instance.gender in ("men", "women"):
                    self.initial[f"{self.instance.gender}_open_time"] = sched[1]
                    self.initial[f"{self.instance.gender}_close_time"] = sched[2]
            else:
                self.fields["work_days"].initial = ["6", "0", "1", "2", "3", "4"]

    def tariff_groups(self):
        for gender, label in (("men", "آقایان"), ("women", "بانوان")):
            yield gender, label, [
                ("عادی", self[f"{gender}_visit_price"], self[f"{gender}_open_time"], self[f"{gender}_close_time"]),
                ("کم‌تردد ۱", self[f"{gender}_off_peak_price"], self[f"{gender}_off_peak_start_1"], self[f"{gender}_off_peak_end_1"]),
                ("کم‌تردد ۲", self[f"{gender}_off_peak_price_2"], self[f"{gender}_off_peak_start_2"], self[f"{gender}_off_peak_end_2"]),
            ]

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

    def clean_cover_image(self):
        image = self.cleaned_data.get("cover_image")
        if self.fields["cover_image"].required and not image:
            raise forms.ValidationError("تصویر اصلی باشگاه اجباری است.")
        if image and "cover_image" in self.files:
            validate_upload_image(image)
        return image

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

        group = cleaned.get("gender")
        if group in ("men", "women"):
            for suffix in ("open_time", "close_time"):
                key = f"{group}_{suffix}"
                if key not in self.data:
                    cleaned[key] = cleaned.get(f"work_{suffix}")
        days = cleaned.get("work_days") or []
        primary_group = "women" if group == "women" else "men"
        open_t = cleaned.get(f"{primary_group}_open_time")
        close_t = cleaned.get(f"{primary_group}_close_time")
        if open_t and close_t:
            cleaned["working_hours"] = _format_working_hours(days, open_t, close_t)
            if group == "both" and cleaned.get("women_open_time") and cleaned.get("women_close_time"):
                cleaned["working_hours"] = (
                    "آقایان " + cleaned["working_hours"] + "، بانوان " +
                    _format_working_hours(days, cleaned["women_open_time"], cleaned["women_close_time"])
                )
            # ذخیرهٔ ساخت‌یافته برای محاسبهٔ «الان باز است»
            self.instance.work_days = ",".join(str(d) for d in days)
            self.instance.open_time, self.instance.close_time = open_t, close_t
        primary = cleaned.get("primary_contact") or Gym.PRIMARY_CONTACT_PHONE
        secondary = cleaned.get("phone_secondary") or ""
        if primary == Gym.PRIMARY_CONTACT_SECONDARY and not secondary:
            self.add_error(
                "primary_contact",
                "برای انتخاب شماره ۲ به‌عنوان پیش‌فرض، ابتدا شماره تماس ۲ را وارد کنید.",
            )

        sports = cleaned.get("sports")
        new_sports = (cleaned.get("new_sports") or "").strip()
        if not self.instance.pk and (not sports or len(sports) == 0) and not new_sports:
            self.add_error(
                "sports",
                "حداقل یک رشته از لیست انتخاب کنید یا در فیلد «رشته‌های جدید» بنویسید.",
            )

        active_genders = ("men", "women") if cleaned.get("gender") == "both" else (("women",) if cleaned.get("gender") == "women" else ("men",))
        for gender in active_genders:
            opening, closing = f"{gender}_open_time", f"{gender}_close_time"
            windows = []
            for price, start, end in [
                (f"{gender}_visit_price", opening, closing),
                (f"{gender}_off_peak_price", f"{gender}_off_peak_start_1", f"{gender}_off_peak_end_1"),
                (f"{gender}_off_peak_price_2", f"{gender}_off_peak_start_2", f"{gender}_off_peak_end_2"),
            ]:
                for key in (price, start, end):
                    if cleaned.get(key) is None and key not in self.errors:
                        self.add_error(key, "این فیلد الزامی است.")
                if not cleaned.get(start) or not cleaned.get(end) or start == opening:
                    continue
                def minutes(key):
                    t = cleaned[key]
                    return t.hour * 60 + t.minute

                origin = minutes(opening) if cleaned.get(opening) else 0
                offset = (minutes(start) - origin) % 1440
                duration = (minutes(end) - minutes(start)) % 1440
                if not duration:
                    self.add_error(end, "شروع و پایان بازه باید متفاوت باشند.")
                elif cleaned.get(opening) and cleaned.get(closing) and offset + duration > ((minutes(closing) - origin) % 1440 or 1440):
                    self.add_error(end, "بازه باید داخل ساعت کاری باشد.")
                elif any(offset < right and left < offset + duration for left, right in windows):
                    self.add_error(start, "دو بازه کم‌تردد نباید هم‌پوشانی داشته باشند.")
                else:
                    windows.append((offset, offset + duration))
        if cleaned.get("special_day") and (not cleaned.get("special_open_time") or not cleaned.get("special_close_time")):
            self.add_error("special_open_time", "شروع و پایان این روز را وارد کنید.")
        if (cleaned.get("special_open_time") or cleaned.get("special_close_time")) and not cleaned.get("special_day"):
            self.add_error("special_day", "روز را انتخاب کنید.")
        # اعتبارسنجی کارمند (اگر هر فیلدی پر شده)
        staff_phone = (cleaned.get("staff_phone") or "").strip()
        staff_name = (cleaned.get("staff_full_name") or "").strip()
        staff_pass = cleaned.get("staff_password") or ""
        staff_role = cleaned.get("staff_role") or ""
        any_staff = any([staff_phone, staff_name, staff_pass, staff_role])
        if any_staff:
            if not staff_phone:
                self.add_error("staff_phone", "موبایل کارمند لازم است.")
            if not staff_name:
                self.add_error("staff_full_name", "نام کارمند لازم است.")
            if not staff_role:
                self.add_error("staff_role", "نقش کارمند را انتخاب کنید.")
            if not staff_pass and not User.objects.filter(phone_number=staff_phone).exists():
                self.add_error(
                    "staff_password",
                    "برای کاربر جدید رمز عبور لازم است (حداقل ۶ کاراکتر).",
                )
            gender = cleaned.get("staff_gender")
            if not gender and not User.objects.filter(phone_number=staff_phone).exists():
                self.add_error("staff_gender", "جنسیت کارمند جدید اجباری است.")

        return cleaned

    def _create_inline_sports(self):
        raw = (self.cleaned_data.get("new_sports") or "").strip()
        if not raw:
            return []
        category = SportCategory.objects.order_by("id").first()
        if not category:
            category = SportCategory.objects.create(title="عمومی", slug="general")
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

    def _create_staff(self, gym):
        phone = (self.cleaned_data.get("staff_phone") or "").strip()
        if not phone:
            return None
        role = self.cleaned_data.get("staff_role") or "staff"
        full_name = (self.cleaned_data.get("staff_full_name") or "").strip()
        username = (self.cleaned_data.get("staff_username") or "").strip() or None
        password = self.cleaned_data.get("staff_password") or ""
        gender = self.cleaned_data.get("staff_gender") or "male"

        user = User.objects.filter(phone_number=phone).first()
        if user is None:
            user = User(
                phone_number=phone,
                full_name=full_name,
                username=username,
                gender=gender,
                is_active=True,
            )
            if password:
                user.set_password(password)
            else:
                user.set_unusable_password()
            user.save()
        else:
            if full_name and not user.full_name:
                user.full_name = full_name
                user.save(update_fields=["full_name"])
            if password:
                user.set_password(password)
                user.save(update_fields=["password"])

        access, created = GymStaffAccess.objects.get_or_create(
            user=user,
            gym=gym,
            defaults={"role": role, "is_active": True},
        )
        if not created:
            access.role = role
            access.is_active = True
            access.save(update_fields=["role", "is_active"])
        return access

    def save(self, commit=True):
        gym = super().save(commit=False)
        lat = self.cleaned_data.get("latitude")
        lng = self.cleaned_data.get("longitude")
        if lat is not None:
            gym.latitude = lat
        if lng is not None:
            gym.longitude = lng
        wh = self.cleaned_data.get("working_hours")
        if wh:
            gym.working_hours = wh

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

            gym.peak_windows.filter(weekday__isnull=True).delete()
            active_genders = ("men", "women") if gym.gender == "both" else (("women",) if gym.gender == "women" else ("men",))
            for gender in active_genders:
                for slot in (1, 2):
                    start = self.cleaned_data.get(f"{gender}_off_peak_start_{slot}")
                    end = self.cleaned_data.get(f"{gender}_off_peak_end_{slot}")
                    if start and end:
                        GymPeakWindow.objects.create(gym=gym, gender="female" if gender == "women" else "male", slot=slot, start_time=start, end_time=end, label=f"کم‌تردد {slot} {gender}")

            day = self.cleaned_data.get("special_day")
            if day:
                group = self.cleaned_data.get("special_gender") if gym.gender == "both" else ("female" if gym.gender == "women" else "male")
                GymDayHours.objects.update_or_create(gym=gym, weekday=int(day), gender=group or "male", defaults={"open_time": self.cleaned_data["special_open_time"], "close_time": self.cleaned_data["special_close_time"]})
            self._create_staff(gym)
        return gym


class PlanForm(PlanAccessForm):
    class Meta:
        model = Plan
        fields = [
            "name", "description", "price", "duration_days",
            "token_count", "access", "is_active", "order",
        ]
        widgets = {
            "name": forms.TextInput(attrs=_CTRL),
            "description": forms.Textarea(attrs={**_CTRL, "rows": 3}),
            "price": forms.NumberInput(attrs=_CTRL),
            "duration_days": forms.NumberInput(attrs=_CTRL),
            "token_count": forms.NumberInput(attrs=_CTRL),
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
            "sports": forms.CheckboxSelectMultiple(),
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


class HomeSliderForm(forms.ModelForm):
    class Meta:
        from core.models import HomeSlider as _HS
        model = _HS
        fields = ["title", "description", "image", "url", "button_text", "is_active", "order"]
        widgets = {
            "title": forms.TextInput(attrs=_CTRL),
            "description": forms.Textarea(attrs={**_CTRL, "rows": 3}),
            "url": forms.URLInput(attrs={**_CTRL, "dir": "ltr"}),
            "button_text": forms.TextInput(attrs=_CTRL),
            "is_active": forms.CheckboxInput(attrs=_CHK),
            "order": forms.NumberInput(attrs=_CTRL),
        }

    def clean_image(self):
        return validate_upload_image(self.cleaned_data.get("image"))


class GrantSubscriptionForm(forms.Form):
    user_identifier = forms.CharField(
        label="موبایل یا نام کاربری", widget=forms.TextInput(attrs={**_CTRL, "dir": "ltr"})
    )
    plan = forms.ModelChoiceField(
        label="پلن", queryset=Plan.objects.filter(is_active=True), widget=forms.Select(attrs=_SEL)
    )
    paid_amount = forms.IntegerField(
        label="مبلغ پرداختی (تومان)", min_value=0, initial=0,
        widget=forms.NumberInput(attrs=_CTRL),
        help_text="برای اشتراک هدیه/دستی ۰ بگذارید.",
    )

    def clean_user_identifier(self):
        ident = self.cleaned_data["user_identifier"].strip()
        from django.db.models import Q
        user = User.objects.filter(Q(phone_number=ident) | Q(username=ident)).first()
        if not user:
            raise forms.ValidationError("کاربری با این مشخصات پیدا نشد.")
        if not user.is_active:
            raise forms.ValidationError("حساب این کاربر غیرفعال است.")
        self.user = user
        return ident


class SetPasswordForm(forms.Form):
    new_password = forms.CharField(
        label="رمز جدید", widget=forms.PasswordInput(attrs=_CTRL), min_length=8
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.target = user

    def clean_new_password(self):
        from django.contrib.auth.password_validation import validate_password
        pw = self.cleaned_data["new_password"]
        validate_password(pw, self.target)
        return pw


class GymStaffEditForm(forms.Form):
    full_name = forms.CharField(label="نام و نام خانوادگی", max_length=150, required=False, widget=forms.TextInput(attrs=_CTRL))
    role = forms.ChoiceField(label="نقش", choices=GymStaffAccess.ROLE_CHOICES, widget=forms.Select(attrs=_SEL))
    is_active = forms.BooleanField(label="دسترسی فعال", required=False, widget=forms.CheckboxInput(attrs=_CHK))
    password = forms.CharField(label="رمز جدید، در صورت نیاز", required=False, min_length=6, widget=forms.PasswordInput(attrs=_CTRL))
