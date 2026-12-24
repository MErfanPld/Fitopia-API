"""Transactional gym editor helpers; all submitted child rows are validated before saving."""
from django import forms
from django.core.exceptions import ValidationError
from django.forms import BaseInlineFormSet, inlineformset_factory
from django.core.validators import URLValidator

from gym.models import Gym, GymDayHours, GymPeakWindow, GymPrice, GymVideo, GymBanner
from .image_validators import validate_upload_image, IMAGE_HELP

CTRL = {"class": "form-control"}
SELECT = {"class": "form-select"}
CHECK = {"class": "form-check-input"}
TIME = {**CTRL, "type": "time", "dir": "ltr"}
NUMBER = {**CTRL, "min": "0", "dir": "ltr"}
WEEK_SECONDS = 7 * 86400
GENDERS = {"men": "male", "women": "female"}


def secs(t):
    return t.hour * 3600 + t.minute * 60 + t.second + t.microsecond / 1e6


def shift_span(opening, closing):
    return (secs(closing) - secs(opening)) % 86400


def relative_window(opening, start, end):
    return (secs(start) - secs(opening)) % 86400, (secs(end) - secs(start)) % 86400


def fits_window(opening, closing, start, end):
    offset, duration = relative_window(opening, start, end)
    return bool(duration and offset + duration <= shift_span(opening, closing))


def interval_overlap(a, b):
    # Day-of-week arrays are cyclic; compare adjacent-week copies too.
    return any(a[0] < b[1] + shift and b[0] + shift < a[1] for shift in (-WEEK_SECONDS, 0, WEEK_SECONDS))


def active_groups(value):
    return ("men", "women") if value == "both" else ((value,) if value in GENDERS else ())


class GenderRowForm(forms.ModelForm):
    """Inactive gender records remain visible but their data is immutable in this edit."""
    def __init__(self, *args, active_genders=(), **kwargs):
        self.active_genders = set(active_genders)
        super().__init__(*args, **kwargs)
        self.historical_gender = bool(self.instance.pk and self.instance.gender not in self.active_genders)
        for field in self.fields.values():
            if isinstance(field.widget, forms.TimeInput):
                field.widget.format = "%H:%M"
        if self.is_bound and self.historical_gender:
            for field in self.fields.values():
                field.disabled = True

    def clean(self):
        data = super().clean()
        if not self.historical_gender and data.get("gender") and data["gender"] not in self.active_genders:
            self.add_error("gender", "برای گروه غیرفعال نمی‌توان زمان جدید ثبت کرد.")
        return data


class DayHoursForm(GenderRowForm):
    class Meta:
        model = GymDayHours
        fields = ["weekday", "gender", "is_closed", "open_time", "close_time"]
        widgets = {
            "weekday": forms.Select(attrs=SELECT), "gender": forms.Select(attrs=SELECT),
            "is_closed": forms.CheckboxInput(attrs=CHECK),
            "open_time": forms.TimeInput(attrs=TIME), "close_time": forms.TimeInput(attrs=TIME),
        }

    def clean(self):
        data = super().clean()
        if data.get("is_closed"):
            data["open_time"] = data["close_time"] = None
        else:
            start, end = data.get("open_time"), data.get("close_time")
            if start is None:
                self.add_error("open_time", "شروع این روز را وارد کنید.")
            if end is None:
                self.add_error("close_time", "پایان این روز را وارد کنید.")
            if start is not None and end is not None and start == end:
                self.add_error("close_time", "شروع و پایان باید متفاوت باشند.")
        return data


class DayRateForm(GenderRowForm):
    class Meta:
        model = GymPeakWindow
        fields = ["weekday", "gender", "slot", "start_time", "end_time", "label"]
        widgets = {
            "weekday": forms.Select(attrs=SELECT), "gender": forms.Select(attrs=SELECT),
            "slot": forms.Select(attrs=SELECT),
            "start_time": forms.TimeInput(attrs=TIME), "end_time": forms.TimeInput(attrs=TIME),
            "label": forms.TextInput(attrs=CTRL),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["weekday"].required = True

    def clean(self):
        data = super().clean()
        if data.get("start_time") is not None and data.get("start_time") == data.get("end_time"):
            self.add_error("end_time", "شروع و پایان بازه باید متفاوت باشند.")
        return data


class SportPriceForm(forms.ModelForm):
    class Meta:
        model = GymPrice
        fields = ["sport", "session_price", "monthly_price", "quarterly_price", "yearly_price"]
        widgets = {"sport": forms.Select(attrs=SELECT), **{key: forms.NumberInput(attrs=NUMBER)
                   for key in ("session_price", "monthly_price", "quarterly_price", "yearly_price")}}


    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        if not self.instance.pk:
            for field in ("session_price","monthly_price","quarterly_price","yearly_price"):
                self.initial[field] = None
                self.fields[field].initial = None


class VideoForm(forms.ModelForm):
    video_url = forms.URLField(max_length=200, label="لینک ویدیو", validators=[URLValidator(schemes=["http","https"])],
                               widget=forms.URLInput(attrs={**CTRL, "dir": "ltr"}))

    class Meta:
        model = GymVideo
        fields = ["video_url", "title"]
        widgets = {"title": forms.TextInput(attrs=CTRL)}

    def clean_video_url(self):
        from urllib.parse import urlsplit
        value = self.cleaned_data["video_url"]
        parts = urlsplit(value)
        if parts.username is not None or parts.password is not None:
            raise ValidationError("لینک نباید حاوی نام کاربری یا رمز عبور باشد.")
        return value


class BannerForm(forms.ModelForm):
    class Meta:
        model = GymBanner
        fields = ["image"]
        widgets = {"image": forms.ClearableFileInput(attrs={**CTRL, "accept":"image/png,image/webp"})}

    def clean_image(self):
        upload = self.cleaned_data.get("image")
        if upload and self.add_prefix("image") in self.files:
            validate_upload_image(upload)
        return upload


class SafeInlineFormSet(BaseInlineFormSet):
    key_fields = ()

    def __init__(self, *args, active_genders=(), **kwargs):
        self.active_genders = active_genders
        super().__init__(*args, **kwargs)
        self.expected_ids = set(self.get_queryset().values_list("pk", flat=True))

    def get_form_kwargs(self, index):
        opts = super().get_form_kwargs(index)
        if issubclass(self.form, GenderRowForm):
            opts["active_genders"] = self.active_genders
        return opts

    def add_fields(self, form, index):
        super().add_fields(form, index)
        if getattr(form, "historical_gender", False) and form.is_bound and "DELETE" in form.fields:
            form.fields["DELETE"].disabled = True
        if isinstance(form, BannerForm):
            form.fields["image"].help_text = IMAGE_HELP

    def clean(self):
        super().clean()
        if not self.is_bound:
            return
        if not self.management_form.is_valid():
            return
        if self.initial_form_count() != len(self.expected_ids):
            raise forms.ValidationError("اطلاعات زیرفرم تغییر کرده است؛ صفحه را تازه‌سازی کنید.")
        supplied_ids = []
        pk_name = self.model._meta.pk.name
        for i, form in enumerate(self.forms):
            data = form.cleaned_data
            raw_id = self.data.get(form.add_prefix(pk_name))
            if i < self.initial_form_count():
                try:
                    row_id = int(raw_id)
                except (TypeError, ValueError):
                    raise forms.ValidationError("شناسه زیرفرم معتبر نیست.")
                if row_id not in self.expected_ids or form.instance.pk != row_id:
                    raise forms.ValidationError("رکورد به این باشگاه تعلق ندارد.")
                supplied_ids.append(row_id)
            elif raw_id:
                raise forms.ValidationError("شناسه برای ردیف جدید مجاز نیست.")
        if len(set(supplied_ids)) != len(supplied_ids) or set(supplied_ids) != self.expected_ids:
            raise forms.ValidationError("ردیف‌های فرم تکراری یا ناقص‌اند.")
        if any(self.errors):
            return
        seen = {}
        for form in self.forms:
            if not form.cleaned_data or self._should_delete_form(form):
                continue
            if self.key_fields:
                key = tuple(form.cleaned_data.get(k) for k in self.key_fields)
                if key in seen:
                    raise forms.ValidationError("ردیف‌های تکراری مجاز نیستند.")
                seen[key] = form


class DayHoursFormSet(SafeInlineFormSet):
    key_fields = ("weekday", "gender")


class DayRateFormSet(SafeInlineFormSet):
    key_fields = ("weekday", "gender", "slot")


class SportPriceFormSet(SafeInlineFormSet):
    key_fields = ("sport",)


FORMSETS = {
    "day_hours": inlineformset_factory(Gym, GymDayHours, form=DayHoursForm, formset=DayHoursFormSet, extra=1, can_delete=True, max_num=14, validate_max=True, absolute_max=28),
    "day_rates": inlineformset_factory(Gym, GymPeakWindow, form=DayRateForm, formset=DayRateFormSet, extra=1, can_delete=True, max_num=40, validate_max=True, absolute_max=58),
    "sport_prices": inlineformset_factory(Gym, GymPrice, form=SportPriceForm, formset=SportPriceFormSet, extra=1, can_delete=True, max_num=100, validate_max=True, absolute_max=120),
    "videos": inlineformset_factory(Gym, GymVideo, form=VideoForm, formset=SafeInlineFormSet, extra=1, can_delete=True, max_num=40, validate_max=True, absolute_max=60),
    "banners": inlineformset_factory(Gym, GymBanner, form=BannerForm, formset=SafeInlineFormSet, extra=1, can_delete=True, max_num=40, validate_max=True, absolute_max=60),
}


def editor_formsets(request, form):
    sets = {}
    selected = form.data.get("gender") if form.is_bound else form.instance.gender
    groups = tuple(GENDERS[x] for x in active_groups(selected))
    for prefix, clazz in FORMSETS.items():
        # Legacy clients that do not send a child formset leave it untouched.
        posted = request.method == "POST" and any(k.startswith(prefix + "-") for k in [*request.POST, *request.FILES])
        args = {"instance": form.instance, "prefix": prefix, "active_genders": groups}
        if posted:
            args.update(data=request.POST, files=request.FILES)
        if prefix == "day_rates":
            args["queryset"] = GymPeakWindow.objects.filter(weekday__isnull=False).order_by("weekday", "gender", "slot", "pk")
        sets[prefix] = clazz(**args)
    return sets


def current_rows(form, sets, prefix, attrs):
    fs = sets[prefix]
    if fs.is_bound:
        return [({key: row.cleaned_data.get(key) for key in attrs}, row, row.has_changed())
                for row in fs.forms if row.cleaned_data and not fs._should_delete_form(row)]
    if not form.instance.pk:
        return []
    return [({key: getattr(row, key) for key in attrs}, None, False) for row in fs.get_queryset()]


def validate_related(form, sets):
    """Validate formsets jointly: selected sports, day exceptions and price windows."""
    base_valid = form.is_valid()
    child_valid = True
    for fs in sets.values():
        if fs.is_bound and not fs.is_valid():
            child_valid = False
    if not base_valid or not child_valid:
        return False

    price_rows = current_rows(form, sets, "sport_prices", ["sport"])
    selected_ids = {s.pk for s in form.cleaned_data.get("sports", [])}
    for data, row, changed in price_rows:
        sport = data["sport"]
        if sport and sport.pk not in selected_ids:
            if changed or form.sports_requested:
                if row:
                    row.add_error("sport", "رشته باید در فهرست رشته‌های باشگاه انتخاب شده باشد.")
                else:
                    form.add_error("sports", "رشته دارای تعرفه را حذف نکنید؛ ابتدا تعرفه آن را تعیین تکلیف کنید.")
                child_valid = False

    day_attrs = ["weekday", "gender", "is_closed", "open_time", "close_time"]
    day_rows = current_rows(form, sets, "day_hours", day_attrs)
    if form.cleaned_data.get("special_day"):
        code = int(form.cleaned_data["special_day"])
        group = form.legacy_special_gender
        if sets["day_hours"].is_bound:
            form.add_error("special_day", "روز ویژه را فقط در جدول ساعات ویژه ثبت کنید.")
            child_valid = False
        else:
            day_rows = [item for item in day_rows if (item[0]["weekday"], item[0]["gender"]) != (code, group)]
            day_rows.append(({"weekday":code, "gender":group, "is_closed":False,
                              "open_time":form.cleaned_data["special_open_time"], "close_time":form.cleaned_data["special_close_time"]}, None, True))

    day_rates = current_rows(form, sets, "day_rates", ["weekday", "gender", "slot", "start_time", "end_time"])
    for group in form.active_genders:
        gender = GENDERS[group]
        opening = form.cleaned_data.get(group + "_open_time")
        closing = form.cleaned_data.get(group + "_close_time")
        base_days = set(form.gender_days[group])
        exceptions = {data["weekday"]: (data, row, changed) for data,row,changed in day_rows if data["gender"] == gender}
        schedule = {}
        for day in range(7):
            code = (day + 1) % 7     # Python Monday vs UI Sunday=0
            exception = exceptions.get(code)
            if exception:
                data,row,changed = exception
                if not data["is_closed"]:
                    schedule[day] = (data["open_time"], data["close_time"], row, changed, True)
            elif str(code) in base_days and opening is not None and closing is not None:
                schedule[day] = (opening, closing, None, False, False)

        # Only newly submitted exceptional hours get the stricter cross-day validation;
        # existing legacy records are preserved on unrelated changes.
        shifts = []
        for day,(start,end,row,changed,is_exception) in schedule.items():
            span = shift_span(start,end)
            start_at = day * 86400 + secs(start)
            shifts.append((start_at,start_at+span,row,changed and is_exception))
        for i, a in enumerate(shifts):
            for b in shifts[i+1:]:
                if (a[3] or b[3]) and interval_overlap(a,b):
                    for overlap in (a,b):
                        if overlap[2] is not None and overlap[3]:
                            overlap[2].add_error("open_time", "ساعات کاری این روز با شیفت روز دیگر هم‌پوشانی دارد.")
                    # Legacy single exception has no row object.
                    if a[2] is None and b[2] is None:
                        form.add_error("special_open_time", "ساعت ویژه با شیفت روز دیگر هم‌پوشانی دارد.")
                    child_valid = False

        weekly_rates = [item for item in day_rates if item[0]["gender"] == gender]
        intervals = []
        for slot in (1,2):
            prefix = group + "_off_peak_"
            price_key = prefix + ("price" if slot == 1 else "price_2")
            price = form.cleaned_data.get(price_key)
            related = [item for item in weekly_rates if item[0]["slot"] == slot]
            general = form.general_windows.get((group,slot))
            if general is None and price is not None and form.slot_requested.get((group,slot)) and not related and (price != form.original_slot_prices[(group,slot)] or (group,slot) in form.original_windows):
                form.add_error(prefix + "start_" + str(slot), "برای این تعرفه بازه عمومی یا روزانه ثبت کنید.")
                child_valid = False
            if related and price is None and (form.slot_requested.get((group,slot)) or any(x[2] for x in related)):
                # Existing day rates can retain their previously configured legacy
                # fallback if the editor made no actual pricing/window change.
                old_price = form.original_slot_prices[(group,slot)]
                if old_price is not None or any(x[2] for x in related):
                    form.add_error(price_key, "برای بازه روزانه این تعرفه مبلغ وارد کنید.")
                    child_valid = False
            if general and opening is not None:
                start,end,changed = general
                off,dur = relative_window(opening,start,end)
                if dur:
                    for day in range(7):
                        absolute = day * 86400 + secs(start)
                        intervals.append((absolute,absolute+dur,slot,None,changed))

        for data,row,changed in weekly_rates:
            day = data["weekday"]
            if day is None:
                continue
            start,end = data["start_time"],data["end_time"]
            if start is None or end is None:
                continue
            absolute = day*86400 + secs(start)
            dur = (secs(end) - secs(start)) % 86400
            # GymPeakWindow weekdays refer to the actual calendar start of that
            # window, not the ordinary shift start. Include prior overnight carry.
            code = (day + 1) % 7
            closed = code in exceptions and exceptions[code][0]["is_closed"]
            containing = [item for item in shifts if any(
                item[0] + week <= absolute and absolute + dur <= item[1] + week
                for week in (-WEEK_SECONDS,0,WEEK_SECONDS))]
            if closed or not dur or not containing:
                if changed and row:
                    row.add_error("end_time", "بازه روزانه باید در ساعت کاری همان روز یا ادامهٔ شیفت شبانه باشد.")
                    child_valid = False
                continue
            intervals.append((absolute,absolute+dur,data["slot"],row,changed or any(x[3] for x in containing)))

        for i,a in enumerate(intervals):
            for b in intervals[i+1:]:
                if a[2] != b[2] and (a[4] or b[4]) and interval_overlap(a,b):
                    for item in (a,b):
                        if item[3] is not None and item[4]:
                            item[3].add_error("start_time", "تعرفه‌های کم‌تردد ۱ و ۲ هم‌پوشانی دارند.")
                    if any(item[3] is None and item[4] for item in (a,b)):
                        form.add_error(group + "_off_peak_start_2", "بازه‌های کم‌تردد عمومی و روزانه هم‌پوشانی دارند.")
                    child_valid = False
    return child_valid and not form.errors


def save_related(gym, formsets):
    for fs in formsets.values():
        if fs.is_bound:
            fs.instance = gym
            fs.save()
