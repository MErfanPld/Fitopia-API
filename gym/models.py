from django.conf import settings
from django.db import models
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
import os
import uuid
import time
from django.utils import timezone
from django.utils.text import slugify


def upload_gym_cover_image(instance, filename):
    short_name = slugify(instance.name, allow_unicode=True)[:50]
    ext = filename.split('.')[-1]
    unique_name = f"{int(time.time())}_{uuid.uuid4().hex[:8]}_{short_name}.{ext}"
    return os.path.join('uploads/gym/cover', unique_name)


class SportCategory(models.Model):
    title = models.CharField(max_length=100, verbose_name="عنوان دسته‌بندی")
    slug = models.SlugField(unique=True, verbose_name="اسلاگ")

    class Meta:
        verbose_name = "دسته‌بندی ورزشی"
        verbose_name_plural = "دسته‌بندی‌های ورزشی"

    def __str__(self):
        return self.title


class Sport(models.Model):
    category = models.ForeignKey(
        SportCategory, on_delete=models.CASCADE, related_name="sports", verbose_name="دسته‌بندی"
    )
    name = models.CharField(max_length=100, verbose_name="نام رشته ورزشی")

    class Meta:
        verbose_name = "رشته ورزشی"
        verbose_name_plural = "رشته‌های ورزشی"

    def __str__(self):
        return self.name


class GymFacility(models.Model):
    title = models.CharField(max_length=100, verbose_name="نام امکانات")

    class Meta:
        verbose_name = "امکانات باشگاه"
        verbose_name_plural = "امکانات باشگاه"

    def __str__(self):
        return self.title


class GymQuerySet(models.QuerySet):
    def public(self):
        """باشگاه‌های واقعی (بدون فضای کاری مربیان مستقل)."""
        return self.exclude(kind="coach_studio")


class Gym(models.Model):
    PRIMARY_CONTACT_PHONE = "phone"
    PRIMARY_CONTACT_SECONDARY = "phone_secondary"
    PRIMARY_CONTACT_CHOICES = [
        (PRIMARY_CONTACT_PHONE, "شماره تماس ۱ (اصلی)"),
        (PRIMARY_CONTACT_SECONDARY, "شماره تماس ۲"),
    ]

    name = models.CharField(max_length=150, verbose_name="نام باشگاه")
    description = models.TextField(blank=True, verbose_name="توضیحات")
    address = models.TextField(verbose_name="آدرس")
    phone = models.CharField(max_length=20, verbose_name="شماره تماس ۱")
    phone_secondary = models.CharField(
        max_length=20,
        blank=True,
        default="",
        verbose_name="شماره تماس ۲",
        help_text="اختیاری — شماره دوم باشگاه",
    )
    primary_contact = models.CharField(
        max_length=20,
        choices=PRIMARY_CONTACT_CHOICES,
        default=PRIMARY_CONTACT_PHONE,
        verbose_name="شماره پیش‌فرض تماس",
        help_text="کدام شماره هنگام تماس/فراخوانی استفاده شود",
    )
    sports = models.ManyToManyField(Sport, related_name="gyms", verbose_name="رشته‌های ورزشی")
    facilities = models.ManyToManyField(GymFacility, blank=True, related_name="gyms", verbose_name="امکانات")
    latitude = models.FloatField(verbose_name="عرض جغرافیایی")
    longitude = models.FloatField(verbose_name="طول جغرافیایی")
    cover_image = models.ImageField(upload_to=upload_gym_cover_image, blank=True, null=True, verbose_name="تصویر اصلی باشگاه")
    working_hours = models.CharField(max_length=255, blank=True, verbose_name="ساعات کاری")
    rules = models.TextField(blank=True, verbose_name="قوانین و مقررات")
    instagram = models.URLField(blank=True, verbose_name="لینک اینستاگرام")
    telegram = models.URLField(blank=True, verbose_name="لینک تلگرام")
    website = models.URLField(blank=True, verbose_name="وب‌سایت")
    whatsapp = models.CharField(max_length=20, blank=True, verbose_name="شماره واتساپ")
    popularity_score = models.PositiveIntegerField(default=0, verbose_name="امتیاز محبوبیت")
    is_popular = models.BooleanField(default=False, verbose_name="باشگاه محبوب")
    GENDER_CHOICES = [("women", "بانوان"), ("men", "آقایان"), ("both", "آقایان و بانوان")]
    gender = models.CharField(max_length=10, choices=GENDER_CHOICES, default="both", verbose_name="جنسیت باشگاه", help_text="women | men | both")
    is_open = models.BooleanField(default=True, verbose_name="باز است", help_text="وضعیت فعلی باز/بسته بودن باشگاه")
    sport_units_enabled = models.BooleanField(default=False, editable=False, verbose_name="پذیرش تفکیکی بخش‌ها فعال است")
    # ساعات کاری ساخت‌یافته (برای محاسبهٔ «الان باز است»). کد روزها مثل فرم پنل: 6=شنبه، 0=یکشنبه … 5=جمعه
    work_days = models.CharField(max_length=20, blank=True, default="", verbose_name="روزهای کاری (کد)")
    open_time = models.TimeField(null=True, blank=True, verbose_name="ساعت شروع کار")
    close_time = models.TimeField(null=True, blank=True, verbose_name="ساعت پایان کار")

    # Null retains the shared legacy work_days; an explicitly empty string
    # represents no regular days for this gender (special-day overrides still apply).
    men_work_days = models.CharField(max_length=20, null=True, blank=True, default=None, verbose_name="روزهای کاری آقایان (کد)", validators=[RegexValidator(r"^(?:[0-6](?:,[0-6])*)?$", "کد روزهای کاری نامعتبر است.")])
    women_work_days = models.CharField(max_length=20, null=True, blank=True, default=None, verbose_name="روزهای کاری بانوان (کد)", validators=[RegexValidator(r"^(?:[0-6](?:,[0-6])*)?$", "کد روزهای کاری نامعتبر است.")])
    men_open_time = models.TimeField(null=True, blank=True, verbose_name="شروع آقایان")
    men_close_time = models.TimeField(null=True, blank=True, verbose_name="پایان آقایان")
    women_open_time = models.TimeField(null=True, blank=True, verbose_name="شروع بانوان")
    women_close_time = models.TimeField(null=True, blank=True, verbose_name="پایان بانوان")
    men_visit_price = models.PositiveIntegerField(null=True, blank=True, verbose_name="قیمت عادی آقایان")
    women_visit_price = models.PositiveIntegerField(null=True, blank=True, verbose_name="قیمت عادی بانوان")
    off_peak_price = models.PositiveIntegerField(null=True, blank=True, verbose_name="قیمت کم‌تردد")
    men_off_peak_price_2 = models.PositiveIntegerField(null=True, blank=True, verbose_name="قیمت کم‌تردد آقایان ۲")
    women_off_peak_price_2 = models.PositiveIntegerField(null=True, blank=True, verbose_name="قیمت کم‌تردد بانوان ۲")
    men_off_peak_price = models.PositiveIntegerField(null=True, blank=True, verbose_name="قیمت کم‌تردد آقایان")
    women_off_peak_price = models.PositiveIntegerField(null=True, blank=True, verbose_name="قیمت کم‌تردد بانوان")

    # قیمت توافقی با پلتفرم (برای تسویه با باشگاه)
    agreed_visit_price = models.PositiveIntegerField(
        default=0,
        verbose_name="قیمت توافقی هر ورود (تومان)",
        help_text="مبلغ پایه توافق‌شده با باشگاه؛ در peak = ۱۰۰٪، در off-peak = درصد مشخص",
    )
    off_peak_percent = models.PositiveSmallIntegerField(
        default=70,
        verbose_name="درصد قیمت زمان خلوت (off-peak)",
        help_text="مثلاً ۷۰ یعنی در ساعات غیرشلوغ ۷۰٪ قیمت توافقی پرداخت می‌شود",
    )

    KIND_GYM = "gym"
    KIND_COACH_STUDIO = "coach_studio"
    kind = models.CharField(
        max_length=20, default=KIND_GYM, db_index=True, verbose_name="نوع",
        choices=[(KIND_GYM, "باشگاه"), (KIND_COACH_STUDIO, "فضای کاری مربی مستقل")],
        help_text="فضای کاری مربی مستقل در فهرست‌ها و نقشهٔ باشگاه‌ها نمایش داده نمی‌شود.",
    )

    objects = GymQuerySet.as_manager()

    class Meta:
        verbose_name = "باشگاه"
        verbose_name_plural = "باشگاه‌ها"

    @property
    def average_rating(self):
        reviews = self.reviews.all()
        if not reviews.exists():
            return 0
        return round(sum(review.rating for review in reviews) / reviews.count(), 1)

    @property
    def google_map_url(self):
        return f"https://maps.google.com/?q={self.latitude},{self.longitude}"

    @property
    def contact_phone(self):
        if (
            self.primary_contact == self.PRIMARY_CONTACT_SECONDARY
            and self.phone_secondary
        ):
            return self.phone_secondary
        return self.phone

    _DAY_CODES = {"شنبه": "6", "یکشنبه": "0", "دوشنبه": "1", "سه‌شنبه": "2", "چهارشنبه": "3", "پنجشنبه": "4", "جمعه": "5"}
    _GENDER_ALIASES = {"men": "male", "women": "female", "male": "male", "female": "female"}
    _DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

    def schedule_genders(self):
        """Actual customer groups this gym supports, not stale inactive settings."""
        if self.gender == "women":
            return ("female",)
        if self.gender == "men":
            return ("male",)
        return ("male", "female") if self.gender == "both" else ()

    def accepts_schedule_gender(self, gender):
        return self._GENDER_ALIASES.get(gender) in self.schedule_genders()

    @staticmethod
    def _time_value(value):
        """Unsaved model instances and fixture rows can contain ISO time strings."""
        from datetime import time as clock
        from django.utils.dateparse import parse_time
        if isinstance(value, clock):
            return value.replace(tzinfo=None)
        if isinstance(value, str):
            try:
                parsed = parse_time(value)
                return parsed.replace(tzinfo=None) if parsed else None
            except ValueError:
                return None
        return None

    @classmethod
    def _parse_days(cls, value):
        return {part.strip() for part in str(value or "").translate(cls._DIGITS).split(",") if part.strip() in "0123456" and len(part.strip()) == 1}

    @staticmethod
    def _local_at(at=None):
        if at is None:
            return timezone.localtime()
        if timezone.is_naive(at):
            at = timezone.make_aware(at, timezone.get_current_timezone())
        return timezone.localtime(at)

    @staticmethod
    def _day_code(day):
        # GymDayHours/work_days convention: Sun=0, Mon=1, ... Sat=6.
        return (day.weekday() + 1) % 7

    def _legacy_schedule(self):
        """Preserve historical shared days/times and parsed working_hours."""
        import re
        from datetime import time as clock
        opening = self._time_value(self.open_time)
        closing = self._time_value(self.close_time)
        if opening is not None and closing is not None:
            days = self._parse_days(self.work_days) if self.work_days else set("0123456")
            return days, opening, closing
        text = self.working_hours or ""
        m = re.search(r"(\d{1,2}):(\d{2})\s*تا\s*(\d{1,2}):(\d{2})", text.translate(self._DIGITS))
        if not m:
            return None
        try:
            ot, ct = clock(int(m[1]), int(m[2])), clock(int(m[3]), int(m[4]))
        except ValueError:
            return None
        if "شنبه تا پنجشنبه" in text:
            days = set("601234")
        elif "شنبه تا چهارشنبه" in text:
            days = set("60123")
        elif "همه روزها" in text:
            days = set("0123456")
        else:
            # Match longer weekday names first so «شنبه» in «یکشنبه» isn't repeated.
            rest, days = text, set()
            for name in sorted(self._DAY_CODES, key=len, reverse=True):
                if name in rest:
                    days.add(self._DAY_CODES[name])
                    rest = rest.replace(name, " ")
            days = days or set("0123456")
        return days, ot, ct

    def working_schedule(self, gender=None):
        """Return (set of Sun=0 ... Sat=6 day codes, opening, closing).

        None: unknown regular schedule. A tuple with an empty set means known no
        regular opening days; its times may be None. With no gender the original
        shared schedule is returned for backwards-compatible admin callers.
        """
        legacy = self._legacy_schedule()
        if gender is None or gender == "both":
            return legacy
        gender = self._GENDER_ALIASES.get(gender)
        if gender not in self.schedule_genders():
            return None
        prefix = "women" if gender == "female" else "men"
        own_days = getattr(self, f"{prefix}_work_days")
        opening = self._time_value(getattr(self, f"{prefix}_open_time"))
        closing = self._time_value(getattr(self, f"{prefix}_close_time"))
        if opening is None or closing is None:
            # Never combine one gender-specific time with a legacy time.
            opening, closing = (legacy[1], legacy[2]) if legacy else (None, None)
        if own_days is not None:
            days = self._parse_days(own_days)
        elif self.work_days:
            days = self._parse_days(self.work_days)
        elif legacy:
            days = set(legacy[0])
        elif opening is not None and closing is not None:
            days = set("0123456")
        else:
            return None
        return days, opening, closing

    def _day_override(self, rows, day, gender):
        code = self._day_code(day)
        return next((row for row in rows if row.weekday == code and row.gender == gender), None)

    def day_hours(self, at=None, gender=None):
        """The explicit override for the selected local day/group, if any."""
        selected = self._GENDER_ALIASES.get(gender) if gender is not None else ("female" if self.gender == "women" else "male")
        if selected not in self.schedule_genders() or not self.pk:
            return None
        return self._day_override(self.day_schedules.all(), self._local_at(at), selected)

    def _daily_shift(self, regular, override, day):
        """A pair for a known shift, False for a known day off, None if unknown."""
        if override is not None:
            if override.is_closed:
                return False
            opening, closing = self._time_value(override.open_time), self._time_value(override.close_time)
            return (opening, closing) if opening is not None and closing is not None else None
        if regular is None:
            return None
        days, opening, closing = regular
        if str(self._day_code(day)) not in days:
            return False
        return (opening, closing) if opening is not None and closing is not None else None

    def _group_open(self, local, gender, rows):
        regular = self.working_schedule(gender)
        previous = local - timezone.timedelta(days=1)
        today_override = self._day_override(rows, local, gender)
        if today_override is not None and today_override.is_closed:
            # An explicitly closed calendar day bars even yesterday's carry-over.
            return False
        prior_override = self._day_override(rows, previous, gender)
        today = self._daily_shift(regular, today_override, local)
        yesterday = self._daily_shift(regular, prior_override, previous)
        now_t = local.time()
        if today:
            opening, closing = today
            # Half-open intervals: close time itself is not open.
            if opening < closing and opening <= now_t < closing:
                return True
            if opening > closing and now_t >= opening:
                return True
        if yesterday:
            opening, closing = yesterday
            if opening > closing and now_t < closing:
                return True
        # A current-day explicit exception is authoritative outside its hours
        # (unless a known previous overnight shift is still running).
        if today_override is not None and today is not None:
            return False
        if today is None or yesterday is None:
            return None
        return False

    def open_statuses(self, at=None):
        """Compute both gender flags from one consistent timestamp and override list."""
        result = {"male": False, "female": False}
        if not self.is_open:
            return result
        local = self._local_at(at)
        rows = list(self.day_schedules.all()) if self.pk else []
        for group in self.schedule_genders():
            result[group] = self._group_open(local, group, rows)
        return result

    def is_open_now(self, at=None, gender=None):
        """Local-time availability. None means unknown, not closed.

        Without a requested group, returns the union of the actually served groups.
        """
        groups = self.schedule_genders()
        if not self.is_open or not groups:
            return False
        if gender not in (None, "both"):
            selected = self._GENDER_ALIASES.get(gender)
            if selected not in groups:
                return False
            local = self._local_at(at)
            rows = list(self.day_schedules.all()) if self.pk else []
            return self._group_open(local, selected, rows)
        states = self.open_statuses(at).values()
        if True in states:
            return True
        return None if None in states else False

    def _matching_category(self, local, selected, windows):
        """Apply existing slot precedence to generic + day-specific windows."""
        if selected not in self.schedule_genders():
            return 0
        at_time = local.time()
        weekday = local.weekday()  # GymPeakWindow convention: Mon=0 ... Sun=6.
        for window in sorted(windows, key=lambda w: (w.slot, w.pk or 0)):
            if window.gender != selected or window.slot not in (1, 2):
                continue
            start = self._time_value(window.start_time)
            end = self._time_value(window.end_time)
            if start is None or end is None or start == end:
                continue
            if start < end:
                if not start <= at_time < end:
                    continue
                start_day = weekday
            else:
                if at_time >= start:
                    start_day = weekday
                elif at_time < end:
                    start_day = (weekday - 1) % 7
                else:
                    continue
            if window.weekday is None or window.weekday == start_day:
                return window.slot
        return 0

    def is_peak_now(self, at=None, gender=None):
        """Legacy public flag: whether any supported group matches a quiet-price window."""
        groups = self.schedule_genders()
        if gender not in (None, "both"):
            selected = self._GENDER_ALIASES.get(gender)
            if selected not in groups:
                return False
            groups = (selected,)
        local = self._local_at(at)
        windows = list(self.peak_windows.all()) if self.pk else []
        return any(self._matching_category(local, selected, windows) for selected in groups)

    def settlement_category(self, at=None, gender=None):
        """Return matched quiet-price slot (0 for ordinary).

        Weekday-specific windows supplement generic windows. Overnight tails
        use the weekday on which that window started, not the current morning.
        """
        selected = self._GENDER_ALIASES.get(gender) or ("female" if self.gender == "women" else "male")
        windows = list(self.peak_windows.all()) if self.pk else []
        return self._matching_category(self._local_at(at), selected, windows)

    def settlement_price(self, at=None, gender=None):
        selected = self._GENDER_ALIASES.get(gender) or ("female" if self.gender == "women" else "male")
        ordinary = self.women_visit_price if selected == "female" else self.men_visit_price
        ordinary = self.agreed_visit_price if ordinary is None else ordinary
        category = self.settlement_category(at, selected)
        if category:
            first = self.women_off_peak_price if selected == "female" else self.men_off_peak_price
            second = self.women_off_peak_price_2 if selected == "female" else self.men_off_peak_price_2
            price = first if category == 1 else second
            if price is not None:
                return price
            # Preserve the existing negotiated settlement fallback policy.
            if category == 2 and first is not None:
                return first
            if self.off_peak_price is not None:
                return self.off_peak_price
            return ordinary * max(0, min(100, int(self.off_peak_percent or 0))) // 100
        return ordinary

    def __str__(self):
        return self.name


class GymPeakWindow(models.Model):
    """بازه کم‌تردد؛ رکوردهای قدیمی نیز به صورت بازه قیمت کاهش‌یافته محاسبه می‌شوند."""

    WEEKDAY_CHOICES = [
        (0, "دوشنبه"),
        (1, "سه‌شنبه"),
        (2, "چهارشنبه"),
        (3, "پنجشنبه"),
        (4, "جمعه"),
        (5, "شنبه"),
        (6, "یکشنبه"),
    ]

    gym = models.ForeignKey(
        Gym, on_delete=models.CASCADE, related_name="peak_windows", verbose_name="باشگاه"
    )
    gender = models.CharField(max_length=6, choices=[("male", "آقایان"), ("female", "بانوان")], default="male")
    slot = models.PositiveSmallIntegerField(default=1, choices=[(1, "کم‌تردد ۱"), (2, "کم‌تردد ۲")])
    weekday = models.PositiveSmallIntegerField(
        choices=WEEKDAY_CHOICES,
        null=True,
        blank=True,
        verbose_name="روز هفته",
        help_text="خالی = همه روزها",
    )
    start_time = models.TimeField(verbose_name="از ساعت")
    end_time = models.TimeField(verbose_name="تا ساعت")
    label = models.CharField(max_length=100, blank=True, default="", verbose_name="برچسب")

    class Meta:
        verbose_name = "بازه شلوغی"
        verbose_name_plural = "بازه‌های شلوغی باشگاه"
        ordering = ["weekday", "start_time"]

    def __str__(self):
        day = dict(self.WEEKDAY_CHOICES).get(self.weekday, "همه روزها")
        return f"{self.gym.name} — {day} {self.start_time}-{self.end_time}"


class GymPrice(models.Model):
    gym = models.ForeignKey(Gym, on_delete=models.CASCADE, related_name="prices", verbose_name="باشگاه")
    sport = models.ForeignKey(Sport, on_delete=models.CASCADE, verbose_name="رشته ورزشی")
    session_price = models.PositiveIntegerField(default=0, verbose_name="قیمت تک جلسه")
    monthly_price = models.PositiveIntegerField(verbose_name="قیمت ماهانه")
    quarterly_price = models.PositiveIntegerField(default=0, verbose_name="قیمت سه ماهه")
    yearly_price = models.PositiveIntegerField(verbose_name="قیمت سالانه")

    class Meta:
        verbose_name = "تعرفه باشگاه"
        verbose_name_plural = "تعرفه‌های باشگاه"

    def __str__(self):
        return f"{self.gym.name} - {self.sport.name}"


class GymImage(models.Model):
    gym = models.ForeignKey(Gym, on_delete=models.CASCADE, related_name="images", verbose_name="باشگاه")
    image = models.ImageField(upload_to="gyms/gallery/", verbose_name="تصویر")
    title = models.CharField(max_length=100, blank=True, verbose_name="عنوان تصویر")

    class Meta:
        verbose_name = "تصویر باشگاه"
        verbose_name_plural = "گالری تصاویر"

    def __str__(self):
        return self.title or f"Image {self.id}"


class GymVideo(models.Model):
    gym = models.ForeignKey(Gym, on_delete=models.CASCADE, related_name="videos", verbose_name="باشگاه")
    video_url = models.URLField(verbose_name="لینک ویدیو")
    title = models.CharField(max_length=100, blank=True, verbose_name="عنوان ویدیو")

    class Meta:
        verbose_name = "ویدیو باشگاه"
        verbose_name_plural = "ویدیوهای باشگاه"

    def __str__(self):
        return self.title or f"Video {self.id}"


class GymBanner(models.Model):
    gym = models.ForeignKey(Gym, on_delete=models.CASCADE, related_name="banners", verbose_name="باشگاه")
    image = models.ImageField(upload_to="gyms/banners/", verbose_name="بنر")

    class Meta:
        verbose_name = "بنر باشگاه"
        verbose_name_plural = "بنرهای باشگاه"

    def __str__(self):
        return self.gym.name


class GymCoach(models.Model):
    gym = models.ForeignKey(Gym, on_delete=models.CASCADE, related_name="coaches", verbose_name="باشگاه")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="coach_profiles",
        verbose_name="حساب کاربری مربی",
        help_text="لینک به User برای ورود به پنل مربی",
    )
    sports = models.ManyToManyField(Sport, related_name="coaches", blank=True)
    full_name = models.CharField(max_length=100, verbose_name="نام مربی")
    image = models.ImageField(upload_to="gyms/coaches/", verbose_name="تصویر مربی", null=True, blank=True)
    specialty = models.CharField(max_length=100, verbose_name="تخصص")
    bio = models.TextField(blank=True, default="", verbose_name="بیوگرافی مربی")
    is_active = models.BooleanField(default=True, verbose_name="فعال")

    class Meta:
        verbose_name = "مربی"
        verbose_name_plural = "مربیان"
        constraints = [
            models.UniqueConstraint(
                fields=["gym", "user"],
                condition=models.Q(user__isnull=False),
                name="unique_gym_coach_user",
            ),
        ]

    def __str__(self):
        return self.full_name


class GymReview(models.Model):
    gym = models.ForeignKey(Gym, on_delete=models.CASCADE, related_name="reviews", verbose_name="باشگاه")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="gym_reviews", verbose_name="کاربر",
        help_text="خالی = نظر قدیمی ناشناس (پیش از افزودن ارتباط کاربر)",
    )
    name = models.CharField(max_length=100, verbose_name="نام کاربر")
    rating = models.PositiveSmallIntegerField(default=5, verbose_name="امتیاز")
    comment = models.TextField(verbose_name="نظر")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاریخ ثبت")

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["gym", "user"],
                condition=models.Q(user__isnull=False),
                name="unique_review_per_user_per_gym",
            ),
        ]
        verbose_name = "نظر کاربران"
        verbose_name_plural = "نظرات کاربران"

    def __str__(self):
        return f"{self.gym.name} - {self.name}"


class GymBankAccount(models.Model):
    gym = models.OneToOneField(Gym, on_delete=models.CASCADE, related_name="bank_account")
    encrypted_details = models.BinaryField()
    next_payment = models.DateTimeField(null=True, blank=True)


class GymPayout(models.Model):
    gym = models.ForeignKey(Gym, on_delete=models.PROTECT, related_name="payouts")
    amount = models.PositiveBigIntegerField("مبلغ (تومان)")
    paid_at = models.DateTimeField("زمان پرداخت")
    reference = models.CharField("کد پیگیری", max_length=80)
    note = models.CharField("توضیحات", max_length=300, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["gym", "reference"], name="unique_gym_payout_reference"),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="positive_gym_payout"),
        ]


class GymWeeklySettlement(models.Model):
    gym = models.ForeignKey(Gym, on_delete=models.PROTECT, related_name="weekly_settlements")
    period_start = models.DateField("چهارشنبه شروع دوره")
    amount = models.PositiveBigIntegerField("مبلغ تأییدشده (تومان)")
    visit_count = models.PositiveIntegerField(default=0)
    # Null denotes a legacy settlement with no contemporaneous gender snapshot.
    gender_breakdown = models.JSONField(null=True, blank=True, editable=False)
    sport_breakdown = models.JSONField(null=True, blank=True, editable=False)
    confirmed_at = models.DateTimeField(auto_now_add=True)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    payout = models.OneToOneField(GymPayout, on_delete=models.PROTECT, related_name="weekly_settlement")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["gym", "period_start"], name="unique_gym_weekly_period")]


class GymDayHours(models.Model):
    gym = models.ForeignKey(Gym, on_delete=models.CASCADE, related_name="day_schedules")
    weekday = models.PositiveSmallIntegerField(choices=[(6, "شنبه"), (0, "یکشنبه"), (1, "دوشنبه"), (2, "سه‌شنبه"), (3, "چهارشنبه"), (4, "پنجشنبه"), (5, "جمعه")])
    gender = models.CharField(max_length=6, choices=[("male", "آقایان"), ("female", "بانوان")])
    is_closed = models.BooleanField(default=False, verbose_name="تعطیل")
    open_time = models.TimeField(null=True, blank=True)
    close_time = models.TimeField(null=True, blank=True)

    def clean(self):
        super().clean()
        if self.is_closed:
            if self.open_time is not None or self.close_time is not None:
                raise ValidationError("برای روز تعطیل ساعت شروع/پایان وارد نکنید.")
        elif self.open_time is None or self.close_time is None:
            raise ValidationError("ساعت شروع و پایان روز کاری الزامی است.")
        elif self.open_time == self.close_time:
            raise ValidationError("ساعت شروع و پایان باید متفاوت باشند.")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["gym", "weekday", "gender"], name="unique_gym_day_gender_hours"),
            models.CheckConstraint(
                condition=(
                    models.Q(is_closed=True, open_time__isnull=True, close_time__isnull=True)
                    | models.Q(is_closed=False, open_time__isnull=False, close_time__isnull=False)
                ),
                name="gym_day_hours_closed_or_times",
            ),
        ]


# Explicit sports units live in a separate module to keep the legacy Gym model stable.
from .sport_unit_models import GymSportUnit  # noqa: E402,F401
from .payout_models import GymPayoutSchedule, GymPayoutEvidence  # noqa: E402,F401
