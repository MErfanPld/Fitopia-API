from django.conf import settings
from django.db import models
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
    # ساعات کاری ساخت‌یافته (برای محاسبهٔ «الان باز است»). کد روزها مثل فرم پنل: 6=شنبه، 0=یکشنبه … 5=جمعه
    work_days = models.CharField(max_length=20, blank=True, default="", verbose_name="روزهای کاری (کد)")
    open_time = models.TimeField(null=True, blank=True, verbose_name="ساعت شروع کار")
    close_time = models.TimeField(null=True, blank=True, verbose_name="ساعت پایان کار")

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

    def working_schedule(self):
        """(set کد روزها, open, close) یا None. اول فیلدهای ساخت‌یافته؛ برای باشگاه‌های قدیمی از متن working_hours استخراج می‌شود."""
        import re
        from datetime import time as _t

        if self.open_time and self.close_time:
            days = {d for d in (self.work_days or "").split(",") if d != ""} or set("0123456")
            return days, self.open_time, self.close_time
        text = self.working_hours or ""
        m = re.search(r"(\d{1,2}):(\d{2})\s*تا\s*(\d{1,2}):(\d{2})", text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")))
        if not m:
            return None
        try:
            ot, ct = _t(int(m[1]), int(m[2])), _t(int(m[3]), int(m[4]))
        except ValueError:
            return None
        if "شنبه تا پنجشنبه" in text:
            days = set("601234")
        elif "شنبه تا چهارشنبه" in text:
            days = set("60123")
        elif "همه روزها" in text:
            days = set("0123456")
        else:
            # نام‌های بلندتر اول تا «شنبه» داخل «یکشنبه» دوبار شمرده نشود
            rest, days = text, set()
            for name in sorted(self._DAY_CODES, key=len, reverse=True):
                if name in rest:
                    days.add(self._DAY_CODES[name])
                    rest = rest.replace(name, " ")
            days = days or set("0123456")
        return days, ot, ct

    def is_open_now(self, at=None, gender=None):
        """True/False بر اساس کلید دستی is_open و ساعات کاری (به وقت TIME_ZONE)؛ None یعنی ساعات کاری نامشخص است."""
        if not self.is_open:
            return False
        sched = self.working_schedule()
        exception = self.day_hours(at, gender)
        if sched is None and not exception:
            return None
        days, ot, ct = sched if sched else (set(), exception.open_time, exception.close_time)
        if exception:
            ot, ct = exception.open_time, exception.close_time
            days = set("0123456")
        if self.gender == "both" and not exception:
            if gender == "female" and self.women_open_time and self.women_close_time:
                ot, ct = self.women_open_time, self.women_close_time
            elif gender == "male" and self.men_open_time and self.men_close_time:
                ot, ct = self.men_open_time, self.men_close_time
        local = timezone.localtime(at) if at else timezone.localtime()
        code = lambda d: str((d.weekday() + 1) % 7)  # noqa: E731 — Mon=0 → "1", Sat=5 → "6", Sun=6 → "0"
        now_t = local.time()
        if ot <= ct:
            return code(local) in days and ot <= now_t < ct
        # شیفت شبانه (مثلاً 18:00 تا 02:00): بخش بعد از نیمه‌شب متعلق به روز کاریِ قبل است
        if now_t >= ot:
            return code(local) in days
        if now_t < ct:
            return code(local - timezone.timedelta(days=1)) in days
        return False

    def is_peak_now(self, at=None):
        """آیا الان (یا زمان داده‌شده) در بازه شلوغی باشگاه است؟"""
        at = at or timezone.localtime()
        windows = self.peak_windows.all()
        if not windows.exists():
            return False
        local = timezone.localtime(at)
        t = local.time()
        weekday = local.weekday()  # 0=دوشنبه ... 6=یکشنبه
        for w in windows:
            if w.weekday is not None and w.weekday != weekday:
                continue
            if w.start_time <= w.end_time:
                if w.start_time <= t <= w.end_time:
                    return True
            else:
                # بازه عبوری از نیمه‌شب
                if t >= w.start_time or t <= w.end_time:
                    return True
        return False

    def settlement_category(self, at=None, gender=None):
        """Return the matched pricing window, 0 for ordinary visits."""
        at = timezone.localtime(at) if at else timezone.localtime()
        gender = gender or ("female" if self.gender == "women" else "male")
        windows = self.peak_windows.filter(gender=gender).order_by("slot", "pk")
        for window in windows:
            if window.weekday is not None and window.weekday != at.weekday():
                continue
            t = at.time()
            if (window.start_time <= window.end_time and window.start_time <= t < window.end_time) or (window.start_time > window.end_time and (t >= window.start_time or t < window.end_time)):
                return window.slot
        return 0

    def settlement_price(self, at=None, gender=None):
        gender = gender or ("female" if self.gender == "women" else "male")
        ordinary = self.women_visit_price if gender == "female" else self.men_visit_price
        ordinary = self.agreed_visit_price if ordinary is None else ordinary
        category = self.settlement_category(at, gender)
        if category:
            first = self.women_off_peak_price if gender == "female" else self.men_off_peak_price
            second = self.women_off_peak_price_2 if gender == "female" else self.men_off_peak_price_2
            price = first if category == 1 else second
            if price is not None:
                return price
            if category == 2 and first is not None:
                return first
            if self.off_peak_price is not None:
                return self.off_peak_price
            return int(ordinary * max(0, min(100, int(self.off_peak_percent or 0))) / 100)
        return ordinary

    def day_hours(self, at=None, gender=None):
        local = timezone.localtime(at) if at else timezone.localtime()
        code = (local.weekday() + 1) % 7
        selected = "female" if gender == "female" or self.gender == "women" else "male"
        return next((row for row in self.day_schedules.all() if row.weekday == code and row.gender == selected), None)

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
    confirmed_at = models.DateTimeField(auto_now_add=True)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    payout = models.OneToOneField(GymPayout, on_delete=models.PROTECT, related_name="weekly_settlement")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["gym", "period_start"], name="unique_gym_weekly_period")]


class GymDayHours(models.Model):
    gym = models.ForeignKey(Gym, on_delete=models.CASCADE, related_name="day_schedules")
    weekday = models.PositiveSmallIntegerField(choices=[(6, "شنبه"), (0, "یکشنبه"), (1, "دوشنبه"), (2, "سه‌شنبه"), (3, "چهارشنبه"), (4, "پنجشنبه"), (5, "جمعه")])
    gender = models.CharField(max_length=6, choices=[("male", "آقایان"), ("female", "بانوان")])
    open_time = models.TimeField()
    close_time = models.TimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["gym", "weekday", "gender"], name="unique_gym_day_gender_hours")]
