from django import forms
from django.contrib.auth import get_user_model
from django.utils.text import slugify

from gym.models import Gym, GymCoach, GymFacility, GymPeakWindow, GymDayHours, GymSportUnit, Sport, SportCategory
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
    men_work_days = forms.MultipleChoiceField(required=False, label="روزهای کاری آقایان", choices=WEEKDAY_FA, widget=forms.CheckboxSelectMultiple)
    women_work_days = forms.MultipleChoiceField(required=False, label="روزهای کاری بانوان", choices=WEEKDAY_FA, widget=forms.CheckboxSelectMultiple)
    men_work_days_present = forms.BooleanField(required=False, initial=True, widget=forms.HiddenInput)
    women_work_days_present = forms.BooleanField(required=False, initial=True, widget=forms.HiddenInput)
    sports_present = forms.BooleanField(required=False, initial=True, widget=forms.HiddenInput)
    facilities_present = forms.BooleanField(required=False, initial=True, widget=forms.HiddenInput)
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
    staff_editor_present = forms.BooleanField(required=False, initial=True, widget=forms.HiddenInput)
    staff_editor_enabled = forms.BooleanField(required=False, label="افزودن حساب به این باشگاه", widget=forms.CheckboxInput(attrs=_CHK))
    staff_full_name = forms.CharField(
        required=False, max_length=255,
        label="نام کارمند",
        widget=forms.TextInput(attrs={**_CTRL, "placeholder": "نام و نام خانوادگی"}),
    )
    staff_phone = forms.CharField(
        required=False,
        label="موبایل کارمند",
        widget=forms.TextInput(
            attrs={**_CTRL, "dir": "ltr", "placeholder": "0912...", "autocomplete":"off"}
        ),
    )
    staff_username = forms.CharField(
        required=False, max_length=150,
        label="نام کاربری (اختیاری)",
        widget=forms.TextInput(attrs={**_CTRL, "dir": "ltr", "autocomplete":"off"}),
    )
    staff_password = forms.CharField(
        required=False,
        label="رمز عبور کارمند",
        widget=forms.PasswordInput(attrs={**_CTRL, "placeholder": "حداقل ۸ کاراکتر؛ فقط کاربر جدید", "autocomplete":"new-password"}),
        min_length=8, max_length=128, strip=False,
    )
    staff_units = forms.ModelMultipleChoiceField(queryset=GymSportUnit.objects.none(), required=False,
        label="واحدهای ورزشی مجاز", widget=forms.CheckboxSelectMultiple)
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
            "agreed_visit_price", "off_peak_percent", "off_peak_price",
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
            "popularity_score": forms.NumberInput(attrs={**_CTRL, "min": 0}),
            "agreed_visit_price": forms.NumberInput(attrs={**_CTRL, "min": 0}),
            "off_peak_price": forms.NumberInput(attrs={**_CTRL, "min": 0}),
            "off_peak_percent": forms.NumberInput(attrs={**_CTRL, "min": 0, "max": 100}),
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

        from .gym_admin_forms import active_groups
        self.original_gender = self.instance.gender
        self.original_slot_prices = {}
        self.original_windows = {}
        self.original_days = {}
        self.original_schedule = {}
        self.gender_days = {}
        self.general_windows = {}
        self.slot_requested = {}
        self.active_genders = active_groups(self.data.get("gender")) if self.is_bound else active_groups(self.instance.gender)
        for key in ("agreed_visit_price", "off_peak_price", "off_peak_percent"):
            self.fields[key].required = False
        self.fields["off_peak_percent"].validators.append(__import__("django.core.validators", fromlist=["MaxValueValidator"]).MaxValueValidator(100))
        self.fields["agreed_visit_price"].help_text = "تعرفه پایه توافقی؛ فقط در نبود تعرفه گروه استفاده می‌شود."
        self.fields["off_peak_price"].help_text = "تعرفه عمومی قدیمی؛ فقط در نبود مبلغ گروه استفاده می‌شود."
        self.fields["off_peak_percent"].help_text = "درصد کم‌تردد قدیمی؛ مبنای جایگزین در نبود تعرفه صریح."
        self.fields["popularity_score"].label = "امتیاز محبوبیت"
        # Browser autofill must not turn an optional folded form into a staff
        # operation. The explicit switch is present in the new browser form;
        # old callers submitting actual fields are still supported.
        if self.is_bound and self.data.get("staff_editor_present") and not self.data.get("staff_editor_enabled"):
            for name in ("staff_full_name","staff_phone","staff_role","staff_username","staff_password","staff_gender","staff_units"):
                self.fields[name].disabled=True
        self.fields["staff_password"].help_text = "فقط برای حساب جدید. رمز حساب موجود از این فرم قابل تغییر نیست."
        if self.instance.pk:
            assignable=[unit.pk for unit in self.instance.sport_units.all() if unit.is_active or (
                not self.instance.sport_units_enabled and getattr(unit,"owner_setup_pending",False))]
            self.fields["staff_units"].queryset = self.instance.sport_units.filter(pk__in=assignable).select_related("sport").order_by("sport__name","gender")
            for win in self.instance.peak_windows.filter(weekday__isnull=True).order_by("pk"):
                group = "women" if win.gender == "female" else "men"
                if win.slot in (1, 2):
                    self.original_windows.setdefault((group, win.slot), (win.start_time, win.end_time))
            sched = self.instance.working_schedule()
            if sched:
                self.fields["work_days"].initial = sorted(sched[0])
        else:
            self.fields["work_days"].initial = ["6", "0", "1", "2", "3", "4"]

        for group, model_gender in (("men","male"),("women","female")):
            schedule = self.instance.working_schedule(model_gender) if self.instance.pk else None
            if schedule is None and self.instance.pk:
                base = self.instance.working_schedule()
                raw_days = getattr(self.instance, group + "_work_days")
                own_open = getattr(self.instance, group + "_open_time")
                own_close = getattr(self.instance, group + "_close_time")
                if raw_days is not None or base is not None or (own_open is not None and own_close is not None):
                    days = set(d for d in raw_days.split(",") if d) if raw_days is not None else (base[0] if base else set())
                    schedule = (days, own_open if own_open is not None and own_close is not None else (base[1] if base else None),
                                own_close if own_open is not None and own_close is not None else (base[2] if base else None))
            days = sorted(schedule[0]) if schedule is not None else []
            if not self.instance.pk:
                days = ["6", "0", "1", "2", "3", "4"]
            self.original_days[group] = getattr(self.instance, group + "_work_days")
            self.original_schedule[group] = schedule
            if schedule is not None:
                for i,suffix in ((1,"open_time"),(2,"close_time")):
                    key = f"{group}_{suffix}"
                    if self.initial.get(key) is None:
                        self.initial[key] = schedule[i]
            self.fields[group + "_work_days"].initial = days
            for slot in (1,2):
                start, end = self.original_windows.get((group,slot),(None,None))
                self.fields[f"{group}_off_peak_start_{slot}"].initial = start
                self.fields[f"{group}_off_peak_end_{slot}"].initial = end
                price_key = group + "_off_peak_price" + ("_2" if slot==2 else "")
                self.original_slot_prices[(group,slot)] = getattr(self.instance, price_key)
            if self.is_bound and group not in self.active_genders:
                for key in (group + "_work_days", group + "_work_days_present", group + "_visit_price",
                            group + "_open_time", group + "_close_time", group + "_off_peak_price",
                            group + "_off_peak_price_2", group + "_off_peak_start_1", group + "_off_peak_end_1",
                            group + "_off_peak_start_2", group + "_off_peak_end_2"):
                    self.fields[key].disabled = True
                    # Inactive legacy fallback times must not be written into
                    # the group's actual stored fields.
                    if key in (group + "_open_time", group + "_close_time"):
                        self.initial[key] = getattr(self.instance, key)

        self.sports_requested = self.is_bound and ("sports" in self.data or "sports_present" in self.data or bool(self.data.get("new_sports")))
        self.facilities_requested = self.is_bound and ("facilities" in self.data or "facilities_present" in self.data or bool(self.data.get("new_facilities")))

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

    def _contact_phone(self, name, optional=False):
        import re
        phone = (self.cleaned_data.get(name) or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        if not phone and optional:
            return ""
        if self.instance.pk and phone == getattr(self.instance, name):
            return phone
        phone = re.sub(r"[\s()\-]", "", phone)
        if not re.fullmatch(r"\+?[0-9]{6,15}", phone):
            raise forms.ValidationError("شماره تماس معتبر وارد کنید.")
        return phone

    def clean_phone(self):
        return self._contact_phone("phone")

    def clean_phone_secondary(self):
        return self._contact_phone("phone_secondary", optional=True)

    def clean_agreed_visit_price(self):
        value = self.cleaned_data.get("agreed_visit_price")
        return self.instance.agreed_visit_price if value is None else value

    def clean_off_peak_percent(self):
        value = self.cleaned_data.get("off_peak_percent")
        return self.instance.off_peak_percent if value is None else value

    def clean_off_peak_price(self):
        if "off_peak_price" not in self.data:
            return self.instance.off_peak_price
        return self.cleaned_data.get("off_peak_price")

    def clean_new_sports(self):
        return self._clean_inline_names("new_sports")

    def clean_new_facilities(self):
        return self._clean_inline_names("new_facilities")

    def _clean_inline_names(self, field):
        import re
        items = [x.strip() for x in re.split("[,،]", (self.cleaned_data.get(field) or "")) if x.strip()]
        if any(len(x)>100 for x in items) or len(items)>50:
            raise forms.ValidationError("حداکثر ۵۰ مورد، با حداکثر ۱۰۰ نویسه برای هر مورد مجاز است.")
        return ",".join(dict.fromkeys(items))

    def clean_cover_image(self):
        image = self.cleaned_data.get("cover_image")
        if self.fields["cover_image"].required and not image:
            raise forms.ValidationError("تصویر اصلی باشگاه اجباری است.")
        if image and "cover_image" in self.files:
            validate_upload_image(image)
        return image

    def clean(self):
        import math
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError
        from rest_framework.exceptions import ValidationError as DRFValidationError
        from accounts.otp import normalize_phone
        from .gym_admin_forms import active_groups, fits_window, relative_window
        cleaned = super().clean()
        loc = (cleaned.get("location_input") or "").strip()
        lat, lng = cleaned.get("latitude"), cleaned.get("longitude")
        if loc:
            parsed = parse_lat_lng(loc)
            if parsed:
                cleaned["latitude"], cleaned["longitude"] = lat,lng = parsed
            else:
                self.add_error("location_input", "مختصات از لینک استخراج نشد. لینک کامل یا lat, lng وارد کنید.")
        if lat is None or lng is None or not all(math.isfinite(v) for v in (lat,lng)) or not (-90<=lat<=90 and -180<=lng<=180):
            self.add_error("location_input", "مختصات معتبر موقعیت باشگاه اجباری است.")

        group = cleaned.get("gender")
        self.active_genders = active_groups(group)
        self.legacy_special_gender = None
        self.day_values = {}
        parts = []
        all_days = set()
        primary_group = "women" if group=="women" else "men"
        for gender in self.active_genders:
            explicit_days = gender + "_work_days_present" in self.data or gender + "_work_days" in self.data
            if explicit_days:
                days = cleaned.get(gender+"_work_days") or []
                value = ",".join(d for d,_ in WEEKDAY_FA if d in days)
            elif "work_days" in self.data:
                days = cleaned.get("work_days") or []
                value = ",".join(d for d,_ in WEEKDAY_FA if d in days)
            elif self.original_days[gender] is not None:
                value = self.original_days[gender]
                days = [d for d in value.split(",") if d]
            else:
                schedule = self.original_schedule[gender]
                days = sorted(schedule[0]) if schedule else ["6","0","1","2","3","4"]
                value = None
            self.day_values[gender] = value
            self.gender_days[gender] = days
            all_days.update(days)
            open_key, close_key = gender+"_open_time", gender+"_close_time"
            for key, suffix in ((open_key,"open_time"), (close_key,"close_time")):
                if key not in self.data:
                    if group in ("men","women") and "work_"+suffix in self.data:
                        cleaned[key] = cleaned.get("work_"+suffix)
                    elif self.instance.pk and self.original_schedule[gender] is not None:
                        cleaned[key] = self.original_schedule[gender][1 if suffix=="open_time" else 2]
            opening, closing = cleaned.get(open_key), cleaned.get(close_key)
            ordinary_key = gender + "_visit_price"
            if ordinary_key not in self.data and self.instance.pk:
                cleaned[ordinary_key] = getattr(self.instance, ordinary_key)
            if cleaned.get(ordinary_key) is None and ordinary_key not in self.errors:
                legacy_actual = self.instance.pk and getattr(self.instance,ordinary_key) is None and (cleaned.get("agreed_visit_price") or 0)>0
                if not legacy_actual:
                    self.add_error(ordinary_key, "قیمت عادی را وارد کنید.")
            if days or opening is not None or closing is not None:
                if opening is None and open_key not in self.errors:
                    self.add_error(open_key, "شروع ساعت کاری را وارد کنید.")
                if closing is None and close_key not in self.errors:
                    self.add_error(close_key, "پایان ساعت کاری را وارد کنید.")
                if opening is not None and opening == closing:
                    self.add_error(close_key, "شروع و پایان ساعات کاری باید متفاوت باشند.")
            label = "آقایان" if gender=="men" else "بانوان"
            if not days and value == "":
                part = "بدون روز کاری ثابت"
            else:
                ordered = [d for d,_ in WEEKDAY_FA if d in days]
                part = _format_working_hours(ordered,opening,closing)
            if part:
                parts.append(label+" "+part if group=="both" else part)
            windows = []
            for slot in (1,2):
                price_key = gender+"_off_peak_price"+("_2" if slot==2 else "")
                start_key,end_key = f"{gender}_off_peak_start_{slot}",f"{gender}_off_peak_end_{slot}"
                requested = any(key in self.data for key in (price_key,start_key,end_key))
                self.slot_requested[(gender,slot)] = requested
                old = self.original_windows.get((gender,slot))
                if not requested:
                    cleaned[price_key] = self.original_slot_prices[(gender,slot)]
                    cleaned[start_key], cleaned[end_key] = old or (None,None)
                price,start,end = cleaned.get(price_key),cleaned.get(start_key),cleaned.get(end_key)
                self.general_windows[(gender,slot)] = None
                if start is None and end is None:
                    # Price-only is validated jointly against weekday windows.
                    continue
                for key in (price_key,start_key,end_key):
                    unchanged_fallback = key == price_key and self.original_slot_prices[(gender,slot)] is None and old == (start,end)
                    if cleaned.get(key) is None and key not in self.errors and not unchanged_fallback:
                        self.add_error(key, "مبلغ، شروع و پایان بازه باید کامل باشند.")
                if start is None or end is None:
                    continue
                self.general_windows[(gender,slot)] = (start,end, (start,end)!=old)
                if start==end:
                    self.add_error(end_key, "شروع و پایان بازه باید متفاوت باشند.")
                    continue
                if opening is None or closing is None or not fits_window(opening,closing,start,end):
                    self.add_error(end_key, "بازه باید داخل ساعت کاری باشد.")
                    continue
                offset,duration = relative_window(opening,start,end)
                if any(offset < right and left < offset+duration for left,right in windows):
                    self.add_error(start_key, "دو بازه کم‌تردد نباید هم‌پوشانی داشته باشند.")
                windows.append((offset,offset+duration))

        if parts:
            cleaned["working_hours"] = "، ".join(parts)
        else:
            cleaned["working_hours"] = self.instance.working_hours or ""
        self.shared_days = ",".join(d for d,_ in WEEKDAY_FA if d in all_days)
        self.shared_open_time = cleaned.get(primary_group+"_open_time")
        self.shared_close_time = cleaned.get(primary_group+"_close_time")

        primary = cleaned.get("primary_contact") or Gym.PRIMARY_CONTACT_PHONE
        if primary == Gym.PRIMARY_CONTACT_SECONDARY and not cleaned.get("phone_secondary"):
            self.add_error("primary_contact", "برای انتخاب شماره ۲، ابتدا شماره تماس ۲ را وارد کنید.")

        if self.instance.pk and not ("sports" in self.data or "sports_present" in self.data):
            cleaned["sports"] = self.instance.sports.all()
        if self.instance.pk and not ("facilities" in self.data or "facilities_present" in self.data):
            cleaned["facilities"] = self.instance.facilities.all()
        if (not self.instance.pk or self.sports_requested) and not cleaned.get("sports") and not cleaned.get("new_sports"):
            self.add_error("sports", "حداقل یک رشته ورزشی انتخاب کنید یا بنویسید.")

        day = cleaned.get("special_day")
        special_open,special_close = cleaned.get("special_open_time"),cleaned.get("special_close_time")
        if day:
            if not special_open or not special_close:
                self.add_error("special_open_time", "شروع و پایان این روز را وارد کنید.")
            elif special_open==special_close:
                self.add_error("special_close_time", "شروع و پایان باید متفاوت باشند.")
            selected_gender = cleaned.get("special_gender") if group=="both" else ("female" if group=="women" else "male")
            if selected_gender not in ("male","female"):
                self.add_error("special_gender", "گروه این روز را انتخاب کنید.")
            else:
                self.legacy_special_gender = selected_gender
        elif special_open or special_close:
            self.add_error("special_day", "روز را انتخاب کنید.")

        # New account provisioning and attaching existing accounts are distinct.
        raw_phone = cleaned.get("staff_phone") or ""
        staff_name = cleaned.get("staff_full_name") or ""
        password = cleaned.get("staff_password") or ""
        role = cleaned.get("staff_role") or ""
        username = cleaned.get("staff_username") or ""
        staff_gender = cleaned.get("staff_gender") or ""
        self.staff_existing_id = None
        if any([raw_phone,staff_name,password,role,username,staff_gender]):
            if not raw_phone:
                self.add_error("staff_phone", "موبایل کارمند لازم است.")
            else:
                try:
                    cleaned["staff_phone"] = phone = normalize_phone(raw_phone)
                except DRFValidationError:
                    self.add_error("staff_phone", "شماره موبایل معتبر وارد کنید.")
                    phone = None
                if phone:
                    existing = User.objects.filter(phone_number=phone).first()
                    if existing:
                        self.staff_existing_id = existing.pk
                        if existing.is_staff or existing.is_superuser or not existing.is_active:
                            self.add_error("staff_phone", "این حساب برای اتصال به باشگاه مجاز نیست.")
                        if password:
                            self.add_error("staff_password", "برای اتصال کاربر موجود نباید رمز عبور وارد شود.")
                        if username and username != existing.username:
                            self.add_error("staff_username", "نام کاربری حساب موجود قابل تغییر نیست.")
                    else:
                        if not staff_name:
                            self.add_error("staff_full_name", "نام کارمند جدید لازم است.")
                        if not staff_gender:
                            self.add_error("staff_gender", "جنسیت کارمند جدید لازم است.")
                        if not password:
                            self.add_error("staff_password", "برای کاربر جدید رمز عبور معتبر لازم است.")
                        else:
                            candidate = User(phone_number=phone, full_name=staff_name, username=username or None, gender=staff_gender)
                            try:
                                validate_password(password, candidate)
                            except DjangoValidationError as exc:
                                self.add_error("staff_password", exc)
                        if username and User.objects.filter(username=username).exists():
                            self.add_error("staff_username", "نام کاربری قبلاً استفاده شده است.")
            if not role:
                self.add_error("staff_role", "نقش کارمند را انتخاب کنید.")
            staff_units = cleaned.get("staff_units")
            if role == "owner" and staff_units:
                self.add_error("staff_units","مالک به همه واحدها دسترسی دارد؛ انتخاب واحد لازم نیست.")
            from gym_panel.permission_teams import gym_owner_setup_in_progress
            pending=self.instance.pk and gym_owner_setup_in_progress(self.instance)
            if self.instance.pk and (self.instance.sport_units_enabled or pending) and role and role!="owner" and not staff_units:
                self.add_error("staff_units","برای کارمند فعال حداقل یک واحد ورزشی مجاز انتخاب کنید.")
        return cleaned

    def _create_inline_sports(self):
        raw = (self.cleaned_data.get("new_sports") or "").strip()
        if not raw:
            return []
        category = SportCategory.objects.order_by("id").first()
        if not category:
            category, _ = SportCategory.objects.get_or_create(slug="general", defaults={"title":"عمومی"})
        created = []
        for part in raw.split(","):
            name = part.strip()
            if not name:
                continue
            sport = Sport.objects.filter(name__iexact=name).order_by("pk").first()
            if sport is None:
                sport = Sport.objects.create(name=name, category=category)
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
            fac = GymFacility.objects.filter(title__iexact=title).order_by("pk").first()
            if fac is None:
                fac = GymFacility.objects.create(title=title)
            created.append(fac)
        return created

    def _create_staff(self, gym):
        phone = self.cleaned_data.get("staff_phone")
        if not phone:
            return None
        user = User.objects.select_for_update().filter(phone_number=phone).first()
        if user is not None:
            if user.pk != self.staff_existing_id or user.is_staff or user.is_superuser or not user.is_active or self.cleaned_data.get("staff_password"):
                raise forms.ValidationError("حساب کارمند تغییر کرده یا برای اتصال مجاز نیست؛ صفحه را تازه‌سازی کنید.")
        else:
            if self.staff_existing_id is not None:
                raise forms.ValidationError("حساب کارمند تغییر کرده است؛ صفحه را تازه‌سازی کنید.")
            user = User(
                phone_number=phone, full_name=self.cleaned_data["staff_full_name"],
                username=self.cleaned_data.get("staff_username") or None,
                gender=self.cleaned_data["staff_gender"], is_active=True, is_staff_user=True,
            )
            user.set_password(self.cleaned_data["staff_password"])
            user.save()
        access, created = GymStaffAccess.objects.get_or_create(
            user=user, gym=gym, defaults={"role":self.cleaned_data["staff_role"], "is_active":True},
        )
        if not created:
            # Existing grants should be edited explicitly. This prevents a
            # second inline registration from silently changing permissions.
            raise forms.ValidationError("این کاربر از قبل به باشگاه متصل است؛ از ویرایش دسترسی استفاده کنید.")
        units = self.cleaned_data.get("staff_units")
        from gym_panel.permission_teams import gym_owner_setup_in_progress
        pending=gym_owner_setup_in_progress(gym)
        if access.role != "owner" and (gym.sport_units_enabled or pending) and not units:
            raise forms.ValidationError("برای کارمند فعال حداقل یک واحد ورزشی مجاز انتخاب کنید.")
        if units:
            access.sport_units.set(units)
        if (hasattr(access,"onboarding_unit_scope") and access.role!="owner" and not gym.sport_units_enabled and pending and units):
            access.onboarding_unit_scope=True
            access.save(update_fields=["onboarding_unit_scope"])
        if not user.is_staff_user:
            # This flag enables only the role-scoped gym panel and is an
            # explicit consequence of attaching the account; never change
            # its password, identity, is_staff or is_superuser.
            user.is_staff_user = True
            user.save(update_fields=["is_staff_user"])
        return access

    def save(self, commit=True):
        gym = super().save(commit=False)
        for group in self.active_genders:
            setattr(gym,group+"_work_days",self.day_values[group])
        # Legacy inactive groups may have relied on the original shared
        # schedule. Materialize only missing fallback values before changing
        # the shared schedule, without overwriting explicit historical data.
        if gym.pk:
            new_legacy_days = set(self.shared_days.split(",")) - {""}
            if not new_legacy_days and self.shared_open_time is not None and self.shared_close_time is not None:
                new_legacy_days = set("0123456")
            for group in ("men","women"):
                old = self.original_schedule[group]
                if group in self.active_genders or old is None:
                    continue
                if self.original_days[group] is None and set(old[0]) != new_legacy_days:
                    setattr(gym,group+"_work_days",",".join(d for d,_ in WEEKDAY_FA if d in old[0]))
                old_open,old_close = old[1:]
                if (old_open,old_close)!=(self.shared_open_time,self.shared_close_time) and old_open is not None and old_close is not None:
                    if getattr(gym,group+"_open_time") is None and getattr(gym,group+"_close_time") is None:
                        setattr(gym,group+"_open_time",old_open)
                        setattr(gym,group+"_close_time",old_close)
        gym.work_days = self.shared_days
        gym.open_time, gym.close_time = self.shared_open_time, self.shared_close_time
        if not commit:
            return gym

        from django.db import transaction
        with transaction.atomic():
            gym.save()
            self.save_m2m()
            sports = list(self.cleaned_data.get("sports") or [])
            sports.extend(self._create_inline_sports())
            gym.sports.set(sports)
            facilities = list(self.cleaned_data.get("facilities") or [])
            facilities.extend(self._create_inline_facilities())
            gym.facilities.set(facilities)

            for group in self.active_genders:
                for slot in (1,2):
                    if not self.slot_requested.get((group,slot)):
                        continue
                    rows = gym.peak_windows.filter(weekday__isnull=True, gender="female" if group=="women" else "male", slot=slot).order_by("pk")
                    general = self.general_windows.get((group,slot))
                    if general is None:
                        rows.delete()
                        continue
                    start,end,changed = general
                    row = rows.first()
                    if row is None:
                        GymPeakWindow.objects.create(gym=gym, gender="female" if group=="women" else "male", slot=slot,
                                                     start_time=start,end_time=end,label=f"کم‌تردد {slot}")
                    elif changed:
                        row.start_time,row.end_time = start,end
                        row.save(update_fields=["start_time","end_time"])
                        # Do not silently drop duplicate legacy rows.
            if self.cleaned_data.get("special_day"):
                GymDayHours.objects.update_or_create(
                    gym=gym,weekday=int(self.cleaned_data["special_day"]),gender=self.legacy_special_gender,
                    defaults={"is_closed":False,"open_time":self.cleaned_data["special_open_time"],"close_time":self.cleaned_data["special_close_time"]},
                )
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
    password = forms.CharField(label="رمز جدید، در صورت نیاز", required=False, min_length=8, widget=forms.PasswordInput(attrs={**_CTRL,"autocomplete":"new-password"}))
