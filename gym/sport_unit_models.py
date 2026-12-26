"""One physical complex, many independently administered sports units."""
from datetime import time
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone
from django.utils.dateparse import parse_time


class GymSportUnit(models.Model):
    gym = models.ForeignKey("gym.Gym", on_delete=models.CASCADE, related_name="sport_units", verbose_name="مجموعه ورزشی")
    sport = models.ForeignKey("gym.Sport", on_delete=models.PROTECT, related_name="gym_units", verbose_name="رشته")
    gender = models.CharField(max_length=6, choices=[("male", "آقایان"), ("female", "بانوان")], verbose_name="گروه")
    is_active = models.BooleanField(default=True, verbose_name="فعال")
    owner_setup_pending = models.BooleanField(default=False, editable=False, verbose_name="درخواست راه‌اندازی مالک")
    work_days = models.CharField(max_length=20, blank=True, default="", validators=[RegexValidator(r"^(?:[0-6](?:,[0-6])*)?$", "کد روزها نامعتبر است.")], verbose_name="روزهای کاری")
    open_time = models.TimeField(null=True, blank=True, verbose_name="شروع کار")
    close_time = models.TimeField(null=True, blank=True, verbose_name="پایان کار")
    day_overrides = models.JSONField(default=list, blank=True, verbose_name="استثناهای هفتگی ساعات")
    manager_name = models.CharField(max_length=150, blank=True, verbose_name="نام مدیر بخش")
    manager_phone = models.CharField(max_length=20, blank=True, verbose_name="شماره مدیر بخش")
    # Public membership tariffs must never be conflated with platform payout terms.
    session_price = models.PositiveIntegerField(null=True, blank=True, verbose_name="شهریه تک جلسه")
    monthly_price = models.PositiveIntegerField(null=True, blank=True, verbose_name="شهریه ماهانه")
    quarterly_price = models.PositiveIntegerField(null=True, blank=True, verbose_name="شهریه سه ماهه")
    yearly_price = models.PositiveIntegerField(null=True, blank=True, verbose_name="شهریه سالانه")
    visit_price = models.PositiveIntegerField(null=True, blank=True, verbose_name="مبلغ توافقی هر ورود")
    quiet_start_1 = models.TimeField(null=True, blank=True, verbose_name="شروع کم‌تردد ۱")
    quiet_end_1 = models.TimeField(null=True, blank=True, verbose_name="پایان کم‌تردد ۱")
    quiet_price_1 = models.PositiveIntegerField(null=True, blank=True, verbose_name="مبلغ کم‌تردد ۱")
    quiet_start_2 = models.TimeField(null=True, blank=True, verbose_name="شروع کم‌تردد ۲")
    quiet_end_2 = models.TimeField(null=True, blank=True, verbose_name="پایان کم‌تردد ۲")
    quiet_price_2 = models.PositiveIntegerField(null=True, blank=True, verbose_name="مبلغ کم‌تردد ۲")
    quiet_day_windows = models.JSONField(default=list, blank=True, verbose_name="بازه‌های کم‌تردد مخصوص روز")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "gym"
        verbose_name = "بخش ورزشی"
        verbose_name_plural = "بخش‌های ورزشی"
        ordering = ["gender", "sport_id", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["gym", "sport", "gender"], name="unique_gym_sport_gender_unit"),
            models.CheckConstraint(
                condition=models.Q(gender__in=["male", "female"]), name="unit_known_gender"
            ),
        ]

    def __str__(self):
        return f"{self.gym} — {self.sport} — {self.get_gender_display()}"

    @staticmethod
    def _time(value):
        if isinstance(value, time):
            return value.replace(tzinfo=None)
        try:
            return parse_time(str(value)) if value else None
        except ValueError:
            return None

    @staticmethod
    def _weekday(row):
        # Throughout this model Sunday=0 (same as structured gym hours).
        return row.get("weekday") if isinstance(row, dict) else None

    def clean(self):
        super().clean()
        errors = {}
        days = self.work_days.split(",") if self.work_days else []
        if any(day not in set("0123456") for day in days) or len(days) != len(set(days)):
            errors["work_days"] = "روزها باید کدهای یکتای صفر تا شش باشند."
        if self.is_active:
            if self.gym_id and not self.gym.accepts_schedule_gender(self.gender):
                errors["gender"] = "این گروه در مجموعه ورزشی تعریف نشده است."
            if not days and not self.day_overrides:
                errors["work_days"] = "بخش فعال باید روز کاری داشته باشد."
            if self.visit_price is None:
                errors["visit_price"] = "مبلغ توافقی هر ورود الزامی است؛ صفر صریحاً مجاز است."
        if bool(self.open_time is not None) != bool(self.close_time is not None):
            errors["close_time"] = "شروع و پایان باید هر دو تعریف شوند."
        elif self.open_time is not None and self.open_time == self.close_time:
            errors["close_time"] = "شروع و پایان نباید یکسان باشد."
        if days and self.open_time is None:
            errors["open_time"] = "برای روزهای کاری ساعات شروع و پایان الزامی است."
        if not isinstance(self.day_overrides, list):
            errors["day_overrides"] = "فهرست استثناهای روزانه نامعتبر است."
        else:
            seen = set()
            for row in self.day_overrides:
                weekday = self._weekday(row)
                if type(weekday) is not int or not 0 <= weekday <= 6 or weekday in seen:
                    errors["day_overrides"] = "روزهای استثنا باید کد یکتای صفر تا شش داشته باشند."
                    break
                seen.add(weekday)
                start, end = self._time(row.get("open_time")), self._time(row.get("close_time"))
                closed = row.get("is_closed")
                if type(closed) is not bool or (closed and (row.get("open_time") or row.get("close_time"))) or (not closed and (start is None or end is None or start == end)):
                    errors["day_overrides"] = "برای روز تعطیل ساعت ندهید؛ روز کاری نیازمند ساعت متفاوت شروع و پایان است."
                    break
        for slot in (1, 2):
            start, end, price = (getattr(self, f"{key}_{slot}") for key in ("quiet_start", "quiet_end", "quiet_price"))
            if start is not None or end is not None:
                if start is None or end is None or start == end or price is None:
                    errors[f"quiet_start_{slot}"] = "دو ساعت متفاوت و مبلغ بازهٔ کم‌تردد الزامی است."
            if price is not None and self.visit_price is not None and price > self.visit_price:
                errors[f"quiet_price_{slot}"] = "مبلغ کم‌تردد نمی‌تواند از مبلغ عادی بیشتر باشد."
        if not isinstance(self.quiet_day_windows, list):
            errors["quiet_day_windows"] = "فهرست بازه‌ها نامعتبر است."
        else:
            seen = set()
            for row in self.quiet_day_windows:
                weekday = self._weekday(row)
                slot = row.get("slot") if isinstance(row, dict) else None
                if type(weekday) is not int or not 0 <= weekday <= 6 or type(slot) is not int or slot not in (1, 2) or (weekday, slot) in seen:
                    errors["quiet_day_windows"] = "روز و شمارهٔ بازه باید معتبر و یکتا باشند."
                    break
                seen.add((weekday, slot))
                start, end = self._time(row.get("start_time")), self._time(row.get("end_time"))
                if start is None or end is None or start == end or getattr(self, f"quiet_price_{slot}") is None:
                    errors["quiet_day_windows"] = "ساعت شروع، پایان و مبلغ بازهٔ مربوطه الزامی است."
                    break
        if errors:
            raise ValidationError(errors)

    def _regular_shift(self, day):
        code = (day.weekday() + 1) % 7
        override = next((row for row in self.day_overrides if self._weekday(row) == code), None)
        if override is not None:
            if override.get("is_closed") is True:
                return None
            return self._time(override.get("open_time")), self._time(override.get("close_time"))
        if str(code) in self.work_days.split(","):
            return self._time(self.open_time), self._time(self.close_time)
        return None

    def is_open_at(self, at=None):
        if not self.is_active or not self.gym.is_open or not self.gym.accepts_schedule_gender(self.gender):
            return False
        local = self.gym._local_at(at)
        today_code = (local.weekday() + 1) % 7
        if any(self._weekday(row) == today_code and row.get("is_closed") is True for row in self.day_overrides):
            return False
        now = local.time()
        today = self._regular_shift(local)
        if today and None not in today:
            opening, closing = today
            if (opening < closing and opening <= now < closing) or (opening > closing and now >= opening):
                return True
        previous = self._regular_shift(local - timezone.timedelta(days=1))
        if previous and None not in previous:
            opening, closing = previous
            if opening > closing and now < closing:
                return True
        return False

    def settlement_category(self, at=None):
        local = self.gym._local_at(at)
        now = local.time()
        weekday = (local.weekday() + 1) % 7

        def matches(start, end, day=None):
            start, end = self._time(start), self._time(end)
            if start is None or end is None or start == end:
                return False
            if start < end:
                in_range, start_day = start <= now < end, weekday
            elif now >= start:
                in_range, start_day = True, weekday
            elif now < end:
                in_range, start_day = True, (weekday - 1) % 7
            else:
                return False
            return in_range and (day is None or day == start_day)

        for slot in (1, 2):
            if matches(getattr(self, f"quiet_start_{slot}"), getattr(self, f"quiet_end_{slot}")):
                return slot
            for row in self.quiet_day_windows:
                if row.get("slot") == slot and matches(row.get("start_time"), row.get("end_time"), row.get("weekday")):
                    return slot
        return 0
