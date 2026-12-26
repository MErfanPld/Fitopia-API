"""Contractual unit setup. Inactive rows are retained to prevent fallback reopening."""
from django import forms
from django.contrib import messages
from django.contrib.admin.models import LogEntry, ADDITION, CHANGE
from django.db import transaction, IntegrityError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods
from gym.models import Gym, GymSportUnit, Sport
from .decorators import platform_staff_required


class SportUnitForm(forms.ModelForm):
    work_days = forms.MultipleChoiceField(
        label="روزهای کاری", required=False,
        choices=[("6","شنبه"), ("0","یکشنبه"), ("1","دوشنبه"), ("2","سه‌شنبه"), ("3","چهارشنبه"), ("4","پنجشنبه"), ("5","جمعه")],
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = GymSportUnit
        fields = [
            "sport", "gender", "is_active", "manager_name", "manager_phone",
            "work_days", "open_time", "close_time", "day_overrides",
            "session_price", "monthly_price", "quarterly_price", "yearly_price",
            "visit_price", "quiet_start_1", "quiet_end_1", "quiet_price_1", "quiet_start_2", "quiet_end_2", "quiet_price_2",
            "quiet_day_windows",
        ]
        widgets = {
            field: forms.TimeInput(format="%H:%M", attrs={"type": "time"})
            for field in ("open_time", "close_time", "quiet_start_1", "quiet_end_1", "quiet_start_2", "quiet_end_2")
        }

    def __init__(self, *args, gym, **kwargs):
        self.gym = gym
        super().__init__(*args, **kwargs)
        self.instance.gym = gym
        self.fields["sport"].queryset = Sport.objects.order_by("name")
        self.fields["gender"].choices = [(g,label) for g,label in GymSportUnit._meta.get_field("gender").choices if gym.accepts_schedule_gender(g)]
        self.initial["work_days"] = self.instance.work_days.split(",") if self.instance.work_days else []
        if self.instance.pk:
            # Gender and sport form the stable accounting identity. Change by adding a new unit.
            self.fields["gender"].disabled = True
            self.fields["sport"].disabled = True
            self.fields["gender"].choices = GymSportUnit._meta.get_field("gender").choices
        # These model fields are assembled from structured controls, never raw JSON.
        self.fields["day_overrides"] = forms.JSONField(required=False, widget=forms.HiddenInput)
        self.fields["quiet_day_windows"] = forms.JSONField(required=False, widget=forms.HiddenInput)
        overrides = {row["weekday"]: row for row in self.instance.day_overrides}
        quiet = {(row["weekday"], row["slot"]): row for row in self.instance.quiet_day_windows}
        self.day_labels = list(self.fields["work_days"].choices)
        for day_code, label in self.day_labels:
            day = int(day_code)
            existing = overrides.get(day, {})
            self.fields[f"day_status_{day}"] = forms.ChoiceField(
                label=f"{label} وضعیت", required=False,
                choices=[("", "طبق برنامه ثابت"), ("closed", "تعطیل"), ("custom", "ساعت خاص")],
                initial="closed" if existing.get("is_closed") else ("custom" if existing else ""),
            )
            for field, initial in ((f"day_start_{day}", existing.get("open_time")), (f"day_end_{day}", existing.get("close_time"))):
                self.fields[field] = forms.TimeField(label="ساعت", required=False, initial=GymSportUnit._time(initial),
                    widget=forms.TimeInput(format="%H:%M", attrs={"type": "time", "aria-label": f"{label} ساعت ویژه"}))
            for slot in (1, 2):
                previous = quiet.get((day, slot), {})
                for key in ("start_time", "end_time"):
                    field = f"quiet_{key}_{slot}_{day}"
                    self.fields[field] = forms.TimeField(label=f"{label} کم‌تردد {slot}", required=False, initial=GymSportUnit._time(previous.get(key)),
                        widget=forms.TimeInput(format="%H:%M", attrs={"type": "time", "aria-label": f"{label} کم‌تردد {slot}"}))

        for key, field in self.fields.items():
            if key not in ("is_active", "work_days"):
                field.widget.attrs.setdefault("class", "form-control")

    def clean_work_days(self):
        return ",".join(self.cleaned_data["work_days"])

    def structured_rows(self):
        for day_code, label in self.day_labels:
            day = int(day_code)
            yield (label, self[f"day_status_{day}"], self[f"day_start_{day}"], self[f"day_end_{day}"],
                   self[f"quiet_start_time_1_{day}"], self[f"quiet_end_time_1_{day}"],
                   self[f"quiet_start_time_2_{day}"], self[f"quiet_end_time_2_{day}"])

    def clean(self):
        data = super().clean()
        overrides, quiet = [], []
        for day_code, _ in self.day_labels:
            day = int(day_code)
            status = data.get(f"day_status_{day}")
            start, end = data.get(f"day_start_{day}"), data.get(f"day_end_{day}")
            if status == "closed":
                if start or end:
                    self.add_error(f"day_start_{day}", "برای روز تعطیل ساعت ندهید.")
                overrides.append({"weekday": day, "is_closed": True})
            elif status == "custom":
                if not start or not end or start == end:
                    self.add_error(f"day_start_{day}", "دو ساعت متفاوت لازم است.")
                else:
                    overrides.append({"weekday": day, "is_closed": False, "open_time": start.isoformat(), "close_time": end.isoformat()})
            elif start or end:
                self.add_error(f"day_status_{day}", "برای ساعت ویژه وضعیت روز را انتخاب کنید.")
            for slot in (1, 2):
                start, end = data.get(f"quiet_start_time_{slot}_{day}"), data.get(f"quiet_end_time_{slot}_{day}")
                if start or end:
                    if not start or not end or start == end or data.get(f"quiet_price_{slot}") is None:
                        self.add_error(f"quiet_start_time_{slot}_{day}", "دو ساعت متفاوت و مبلغ بازه لازم است.")
                    else:
                        quiet.append({"weekday": day, "slot": slot, "start_time": start.isoformat(), "end_time": end.isoformat()})
        data["day_overrides"] = overrides
        data["quiet_day_windows"] = quiet
        if not self.errors:
            pair = GymSportUnit.objects.filter(gym=self.gym, sport=data.get("sport"), gender=data.get("gender"))
            if self.instance.pk:
                pair = pair.exclude(pk=self.instance.pk)
            if pair.exists():
                raise forms.ValidationError("این رشته برای همین گروه قبلاً تعریف شده است.")
        return data


@platform_staff_required
def unit_list(request, pk):
    gym = get_object_or_404(Gym, pk=pk)
    units = gym.sport_units.select_related("sport", "gym").prefetch_related("staff_accesses")
    return render(request, "platform_admin/sport_units_list.html", {"gym": gym, "units": units})


@platform_staff_required
@require_http_methods(["GET", "POST"])
def unit_edit(request, pk, unit_id=None):
    gym = get_object_or_404(Gym, pk=pk)
    unit = get_object_or_404(gym.sport_units, pk=unit_id) if unit_id is not None else GymSportUnit(gym=gym)
    form = SportUnitForm(request.POST if request.method == "POST" else None, gym=gym, instance=unit)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                # All edits use the same parent lock as admission and operational changes.
                locked_gym = Gym.objects.select_for_update().get(pk=gym.pk)
                was_new = not unit.pk
                saved = form.save(commit=False)
                saved.gym = locked_gym
                saved.full_clean()
                if locked_gym.sport_units_enabled and saved.is_active:
                    saved.owner_setup_pending = False
                saved.save()
                # Keep the global union for plan configuration/older read clients.
                if locked_gym.sport_units_enabled:
                    locked_gym.sports.add(saved.sport_id)
                LogEntry.objects.log_actions(
                    user_id=request.user.pk, queryset=GymSportUnit.objects.filter(pk=saved.pk), action_flag=ADDITION if was_new else CHANGE,
                    change_message="تعریف بخش ورزشی" if was_new else "ویرایش بخش ورزشی",
                )
        except (IntegrityError, forms.ValidationError):
            form.add_error(None, "اطلاعات تغییر کرده یا بخش تکراری است. دوباره بررسی کنید.")
        else:
            messages.success(request, "بخش ورزشی ذخیره شد.")
            return redirect("platform_admin:gym_units", pk=gym.pk)
    return render(request, "platform_admin/sport_unit_form.html", {"gym": gym, "unit": unit, "form": form})


@platform_staff_required
@require_http_methods(["POST"])
def unit_activate(request, pk):
    if request.POST.get("confirm") != "activate":
        messages.error(request, "تأیید فعال‌سازی الزامی است.")
        return redirect("platform_admin:gym_units", pk=pk)
    with transaction.atomic():
        gym = get_object_or_404(Gym.objects.select_for_update(), pk=pk)
        if gym.sport_units_enabled:
            messages.info(request, "پذیرش تفکیکی از قبل فعال است.")
            return redirect("platform_admin:gym_units", pk=pk)
        active_units = list(gym.sport_units.select_for_update().filter(is_active=True))
        if not active_units or set(gym.schedule_genders()) != {unit.gender for unit in active_units}:
            messages.error(request, "برای همه گروه‌های پذیرش مجموعه حداقل یک بخش فعال و معتبر تعریف کنید.")
            return redirect("platform_admin:gym_units", pk=pk)
        try:
            for unit in active_units:
                unit.full_clean()
        except forms.ValidationError:
            messages.error(request, "برخی تنظیمات بخش‌های فعال ناقص هستند.")
            return redirect("platform_admin:gym_units", pk=pk)
        ids = {unit.pk for unit in active_units}
        # Stop accidental lockouts: configure each employee's active assignment first.
        granted = gym.staff_accesses.select_for_update().filter(is_active=True).exclude(role="owner").prefetch_related("sport_units")
        missing = [access.pk for access in granted if not any(unit.pk in ids for unit in access.sport_units.all())]
        if missing:
            messages.error(request, f"{len(missing)} کارمند فعال هنوز بخش ورزشی مجاز ندارد. ابتدا دسترسی‌ها را مشخص کنید.")
            return redirect("platform_admin:gym_units", pk=pk)
        # The platform has explicitly approved and priced these active units.
        gym.sport_units.filter(pk__in=ids).update(owner_setup_pending=False)
        gym.sport_units_enabled = True
        gym.save(update_fields=["sport_units_enabled"])
        gym.sports.add(*(unit.sport_id for unit in active_units))
        LogEntry.objects.log_actions(user_id=request.user.pk, queryset=Gym.objects.filter(pk=gym.pk),
            action_flag=CHANGE, change_message="فعال‌سازی پذیرش تفکیکی بخش‌ها")
    messages.success(request, "پذیرش تفکیکی بخش‌ها فعال شد؛ تنظیمات کلی قدیمی دیگر مبنای پذیرش و تسویه نیست.")
    return redirect("platform_admin:gym_units", pk=pk)
