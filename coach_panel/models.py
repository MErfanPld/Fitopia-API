"""پنل مربی — ثبت تمرین، PR، بانک حرکات، عکس پیشرفت، شبکه اجتماعی"""
import os
import time
import uuid

from django.conf import settings
from django.db import models


def upload_progress_photo(instance, filename):
    ext = filename.rsplit(".", 1)[-1]
    name = f"{int(time.time())}_{uuid.uuid4().hex[:8]}.{ext}"
    return os.path.join("uploads/coach/progress", name)


class Exercise(models.Model):
    MUSCLE_CHOICES = [
        ("chest", "سینه"), ("back", "پشت"), ("shoulders", "شانه"), ("arms", "بازو"),
        ("legs", "پا"), ("core", "میان‌تنه"), ("full_body", "کل بدن"),
        ("cardio", "هوازی"), ("other", "سایر"),
    ]
    gym = models.ForeignKey("gym.Gym", on_delete=models.CASCADE, related_name="exercises", null=True, blank=True)
    coach = models.ForeignKey("gym.GymCoach", on_delete=models.CASCADE, related_name="exercises", null=True, blank=True)
    name = models.CharField(max_length=150, verbose_name="نام حرکت")
    muscle_group = models.CharField(max_length=30, choices=MUSCLE_CHOICES, default="other")
    equipment = models.CharField(max_length=100, blank=True, verbose_name="تجهیزات")
    instructions = models.TextField(blank=True, verbose_name="توضیحات")
    video_url = models.URLField(blank=True, verbose_name="لینک ویدیو")
    is_public = models.BooleanField(default=True, verbose_name="عمومی در باشگاه")
    created_at = models.DateTimeField(auto_now_add=True)

    # ── کتابخانهٔ حرفه‌ای حرکات (gym=None ⇒ کتابخانهٔ سراسری) ──
    PRIMARY_CHOICES = [
        ("chest", "سینه"), ("back", "پشت"), ("shoulders", "سرشانه"), ("biceps", "جلو بازو"),
        ("triceps", "پشت بازو"), ("forearms", "ساعد"), ("legs", "پا"), ("glutes", "باسن"),
        ("abs", "شکم و میان‌تنه"), ("calves", "ساق پا"), ("neck", "گردن"), ("full_body", "کل بدن"),
    ]
    LEVEL_CHOICES = [("beginner", "مبتدی"), ("intermediate", "متوسط"), ("advanced", "پیشرفته")]
    CATEGORY_CHOICES = [
        ("bodybuilding", "بدنسازی"), ("strength", "قدرتی"), ("powerlifting", "پاورلیفتینگ"),
        ("olympic", "وزنه‌برداری المپیک"), ("strongman", "استرانگمن"), ("plyometrics", "پلایومتریک"),
        ("cardio", "هوازی"), ("mobility", "تحرک‌پذیری و کشش"), ("functional", "فانکشنال"),
    ]
    name_en = models.CharField(max_length=150, blank=True, db_index=True, verbose_name="نام انگلیسی")
    name_fa = models.CharField(max_length=150, blank=True, db_index=True, verbose_name="نام فارسی")
    description = models.TextField(blank=True, verbose_name="شرح")
    primary_muscle = models.CharField(max_length=20, choices=PRIMARY_CHOICES, blank=True, db_index=True, verbose_name="عضلهٔ اصلی")
    target_muscles = models.JSONField(default=list, blank=True, verbose_name="عضلات هدف (جزئی)")
    secondary_muscles = models.JSONField(default=list, blank=True, verbose_name="عضلات کمکی")
    equipment_key = models.CharField(max_length=30, blank=True, db_index=True, verbose_name="کلید تجهیزات")
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, blank=True, db_index=True, verbose_name="دسته")
    training_types = models.JSONField(default=list, blank=True, verbose_name="نوع تمرین")
    level = models.CharField(max_length=20, choices=LEVEL_CHOICES, blank=True, db_index=True, verbose_name="سطح")
    mechanic = models.CharField(max_length=20, blank=True, verbose_name="مکانیک")
    force = models.CharField(max_length=20, blank=True, verbose_name="نوع نیرو")
    steps = models.JSONField(default=list, blank=True, verbose_name="مراحل اجرا")
    images = models.JSONField(default=list, blank=True, verbose_name="تصاویر")
    tags = models.JSONField(default=list, blank=True, verbose_name="برچسب‌ها")
    sets_hint = models.CharField(max_length=20, blank=True, verbose_name="ست پیشنهادی")
    reps_hint = models.CharField(max_length=20, blank=True, verbose_name="تکرار پیشنهادی")
    rest_hint = models.PositiveIntegerField(null=True, blank=True, verbose_name="استراحت پیشنهادی (ثانیه)")
    source = models.CharField(max_length=40, blank=True, verbose_name="منبع")
    source_id = models.CharField(max_length=120, blank=True, db_index=True, verbose_name="شناسه در منبع")

    class Meta:
        verbose_name = "حرکت"
        verbose_name_plural = "بانک حرکات"
        ordering = ["name"]

    def __str__(self):
        return self.name


class WorkoutSession(models.Model):
    coach = models.ForeignKey("gym.GymCoach", on_delete=models.CASCADE, related_name="workout_sessions")
    student = models.ForeignKey("gym_panel.CoachStudent", on_delete=models.CASCADE, related_name="workout_sessions")
    gym = models.ForeignKey("gym.Gym", on_delete=models.CASCADE, related_name="workout_sessions")
    title = models.CharField(max_length=200, blank=True, default="", verbose_name="عنوان")
    performed_at = models.DateTimeField(verbose_name="زمان تمرین")
    duration_minutes = models.PositiveIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)
    feeling = models.PositiveSmallIntegerField(null=True, blank=True, help_text="1-10 احساس کلی")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "جلسه تمرین"
        verbose_name_plural = "تاریخچه تمرینات"
        ordering = ["-performed_at"]


class WorkoutSet(models.Model):
    session = models.ForeignKey(WorkoutSession, on_delete=models.CASCADE, related_name="sets")
    exercise = models.ForeignKey(Exercise, on_delete=models.PROTECT, related_name="sets")
    set_number = models.PositiveIntegerField(default=1)
    reps = models.PositiveIntegerField(null=True, blank=True)
    weight_kg = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True, verbose_name="وزن (کیلو)")
    duration_seconds = models.PositiveIntegerField(null=True, blank=True)
    rpe = models.PositiveSmallIntegerField(null=True, blank=True, help_text="1-10")
    notes = models.CharField(max_length=255, blank=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "set_number", "id"]


class PersonalRecord(models.Model):
    UNIT_CHOICES = [("kg", "کیلوگرم"), ("reps", "تکرار"), ("seconds", "ثانیه"), ("m", "متر")]
    coach = models.ForeignKey("gym.GymCoach", on_delete=models.CASCADE, related_name="personal_records")
    student = models.ForeignKey("gym_panel.CoachStudent", on_delete=models.CASCADE, related_name="personal_records")
    gym = models.ForeignKey("gym.Gym", on_delete=models.CASCADE, related_name="personal_records")
    exercise = models.ForeignKey(Exercise, on_delete=models.CASCADE, related_name="prs")
    value = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="مقدار")
    unit = models.CharField(max_length=20, choices=UNIT_CHOICES, default="kg")
    achieved_at = models.DateField(verbose_name="تاریخ ثبت")
    notes = models.TextField(blank=True)
    workout_set = models.ForeignKey(WorkoutSet, on_delete=models.SET_NULL, null=True, blank=True, related_name="prs")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "رکورد شخصی"
        verbose_name_plural = "رکوردهای شخصی"
        ordering = ["-achieved_at", "-created_at"]
        indexes = [
            models.Index(fields=["student", "exercise"]),
            models.Index(fields=["gym", "exercise", "-value"]),
        ]


class ProgressPhoto(models.Model):
    SIDE_CHOICES = [("front", "روبرو"), ("side", "نیم‌رخ"), ("back", "پشت"), ("other", "سایر")]
    coach = models.ForeignKey("gym.GymCoach", on_delete=models.CASCADE, related_name="progress_photos")
    student = models.ForeignKey("gym_panel.CoachStudent", on_delete=models.CASCADE, related_name="progress_photos")
    gym = models.ForeignKey("gym.Gym", on_delete=models.CASCADE, related_name="progress_photos")
    image = models.ImageField(upload_to=upload_progress_photo)
    caption = models.CharField(max_length=255, blank=True)
    side = models.CharField(max_length=20, choices=SIDE_CHOICES, default="front")
    taken_at = models.DateField(verbose_name="تاریخ عکس")
    weight_kg = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "عکس پیشرفت"
        verbose_name_plural = "عکس‌های پیشرفت"
        ordering = ["-taken_at", "-created_at"]


class FeedLike(models.Model):
    post = models.ForeignKey("gym_panel.CoachPost", on_delete=models.CASCADE, related_name="likes")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="coach_feed_likes")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("post", "user")
        ordering = ["-created_at"]


class FeedComment(models.Model):
    post = models.ForeignKey("gym_panel.CoachPost", on_delete=models.CASCADE, related_name="comments")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="coach_feed_comments")
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


# ── مدیریت مالی مربی ─────────────────────────────────────────────
class CoachFee(models.Model):
    """مبلغی که شاگرد باید به مربی بپردازد (شهریه، برنامه، جلسهٔ خصوصی…) — تومان."""
    coach = models.ForeignKey("gym.GymCoach", on_delete=models.CASCADE, related_name="fees", verbose_name="مربی")
    student = models.ForeignKey("gym_panel.CoachStudent", on_delete=models.CASCADE, related_name="fees", verbose_name="شاگرد")
    gym = models.ForeignKey("gym.Gym", on_delete=models.CASCADE, related_name="coach_fees", verbose_name="باشگاه")
    title = models.CharField("عنوان", max_length=120)
    amount = models.PositiveBigIntegerField("مبلغ (تومان)")
    due_date = models.DateField("سررسید", null=True, blank=True)
    note = models.TextField("یادداشت", blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "بدهی شاگرد"
        verbose_name_plural = "بدهی‌های شاگردان"

    def __str__(self):
        return f"{self.title} — {self.amount}"


class CoachPayment(models.Model):
    """پرداختی دریافت‌شده از شاگرد — تومان."""
    METHOD_CHOICES = [("cash", "نقدی"), ("card", "کارت‌به‌کارت"), ("transfer", "واریز بانکی"), ("pos", "کارتخوان"), ("other", "سایر")]
    coach = models.ForeignKey("gym.GymCoach", on_delete=models.CASCADE, related_name="payments_received", verbose_name="مربی")
    student = models.ForeignKey("gym_panel.CoachStudent", on_delete=models.CASCADE, related_name="coach_payments", verbose_name="شاگرد")
    gym = models.ForeignKey("gym.Gym", on_delete=models.CASCADE, related_name="coach_payments", verbose_name="باشگاه")
    fee = models.ForeignKey(CoachFee, on_delete=models.SET_NULL, null=True, blank=True, related_name="payments", verbose_name="بابت")
    amount = models.PositiveBigIntegerField("مبلغ (تومان)")
    paid_at = models.DateField("تاریخ پرداخت")
    method = models.CharField("روش پرداخت", max_length=16, choices=METHOD_CHOICES, default="cash")
    note = models.TextField("یادداشت", blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-paid_at", "-created_at"]
        verbose_name = "پرداخت شاگرد"
        verbose_name_plural = "پرداخت‌های شاگردان"


class CoachAppointment(models.Model):
    """جلسهٔ برنامه‌ریزی‌شدهٔ مربی با شاگرد (برای «امروز» در پنل مربی)."""
    coach = models.ForeignKey("gym.GymCoach", on_delete=models.CASCADE, related_name="appointments", verbose_name="مربی")
    student = models.ForeignKey("gym_panel.CoachStudent", on_delete=models.CASCADE, related_name="appointments", verbose_name="شاگرد")
    gym = models.ForeignKey("gym.Gym", on_delete=models.CASCADE, related_name="coach_appointments", verbose_name="باشگاه")
    starts_at = models.DateTimeField("زمان شروع")
    duration_min = models.PositiveSmallIntegerField("مدت (دقیقه)", default=60)
    title = models.CharField("موضوع جلسه", max_length=120, blank=True, default="")
    done = models.BooleanField("انجام شد", default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["starts_at"]
        verbose_name = "جلسهٔ مربی"
        verbose_name_plural = "جلسات مربی"



class ExerciseFavorite(models.Model):
    """حرکات پرکاربرد/ذخیره‌شدهٔ هر مربی."""
    coach = models.ForeignKey("gym.GymCoach", on_delete=models.CASCADE, related_name="favorite_exercises")
    exercise = models.ForeignKey(Exercise, on_delete=models.CASCADE, related_name="favorited_by")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("coach", "exercise")
        verbose_name = "حرکت ذخیره‌شده"
        verbose_name_plural = "حرکات ذخیره‌شده"


class BodyMeasurement(models.Model):
    """اندازه‌گیری بدن در یک تاریخ مشخص (تاریخچهٔ وزن، چربی، عضله و دورها)."""
    coach = models.ForeignKey("gym.GymCoach", on_delete=models.CASCADE, related_name="body_measurements")
    student = models.ForeignKey("gym_panel.CoachStudent", on_delete=models.CASCADE, related_name="body_measurements")
    gym = models.ForeignKey("gym.Gym", on_delete=models.CASCADE, related_name="body_measurements")
    measured_at = models.DateField("تاریخ اندازه‌گیری")
    weight_kg = models.DecimalField("وزن", max_digits=5, decimal_places=1, null=True, blank=True)
    body_fat_percent = models.DecimalField("درصد چربی", max_digits=4, decimal_places=1, null=True, blank=True)
    muscle_mass_kg = models.DecimalField("تودهٔ عضلانی", max_digits=5, decimal_places=1, null=True, blank=True)
    chest_cm = models.DecimalField("دور سینه", max_digits=5, decimal_places=1, null=True, blank=True)
    waist_cm = models.DecimalField("دور کمر", max_digits=5, decimal_places=1, null=True, blank=True)
    hip_cm = models.DecimalField("دور باسن", max_digits=5, decimal_places=1, null=True, blank=True)
    arm_cm = models.DecimalField("دور بازو", max_digits=5, decimal_places=1, null=True, blank=True)
    thigh_cm = models.DecimalField("دور ران", max_digits=5, decimal_places=1, null=True, blank=True)
    notes = models.CharField("یادداشت", max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-measured_at", "-id"]
        indexes = [models.Index(fields=["student", "measured_at"])]
        verbose_name = "اندازه‌گیری بدن"
        verbose_name_plural = "اندازه‌گیری‌های بدن"


class WorkoutTemplate(models.Model):
    """قالب برنامهٔ تمرینی قابل استفادهٔ مجدد (مستقل از شاگرد). با is_public «برنامهٔ عمومی» مربی می‌شود."""
    coach = models.ForeignKey("gym.GymCoach", on_delete=models.CASCADE, related_name="workout_templates")
    gym = models.ForeignKey("gym.Gym", on_delete=models.CASCADE, related_name="workout_templates")
    title = models.CharField("عنوان", max_length=200)
    description = models.TextField("توضیحات", blank=True)
    is_public = models.BooleanField("برنامهٔ عمومی (نمایش در پروفایل مربی)", default=False)
    level = models.CharField("سطح", max_length=20, blank=True, choices=[("beginner", "مبتدی"), ("intermediate", "متوسط"), ("advanced", "پیشرفته")])
    goal = models.CharField("هدف", max_length=20, blank=True)
    duration_weeks = models.PositiveSmallIntegerField("مدت (هفته)", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "قالب برنامه"
        verbose_name_plural = "قالب‌های برنامه"


class WorkoutTemplateExercise(models.Model):
    template = models.ForeignKey(WorkoutTemplate, on_delete=models.CASCADE, related_name="exercises")
    exercise = models.ForeignKey(Exercise, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    day_of_week = models.PositiveSmallIntegerField(default=0)
    exercise_name = models.CharField(max_length=200)
    sets = models.PositiveIntegerField(default=3)
    reps = models.CharField(max_length=50, default="10")
    weight_kg = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    rest_seconds = models.PositiveIntegerField(default=60)
    tempo = models.CharField(max_length=20, blank=True)
    notes = models.TextField(blank=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["day_of_week", "order", "id"]


# ── هویت عمومی مربی (پیدا شدن توسط شاگردان، معرفی مربیان برتر) ─────────
def upload_coach_avatar(instance, filename):
    ext = filename.rsplit(".", 1)[-1].lower()[:5]
    return f"uploads/coach/avatars/{uuid.uuid4().hex}.{ext}"


class CoachProfile(models.Model):
    """پروفایل عمومی یک مربی (یکی برای هر حساب کاربری، مستقل از باشگاه)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="coach_public_profile")
    handle = models.SlugField("نام کاربری عمومی", max_length=40, unique=True,
                              help_text="شاگردان با این نام مربی را پیدا می‌کنند (حروف انگلیسی، عدد، - و _).")
    display_name = models.CharField("نام نمایشی", max_length=100)
    avatar = models.ImageField("تصویر", upload_to=upload_coach_avatar, null=True, blank=True)
    headline = models.CharField("عنوان کوتاه", max_length=140, blank=True)
    bio = models.TextField("درباره و رزومه", blank=True)
    experience_years = models.PositiveSmallIntegerField("سابقه (سال)", null=True, blank=True)
    specialties = models.JSONField("تخصص‌ها", default=list, blank=True)
    certifications = models.JSONField("مدارک", default=list, blank=True, help_text='[{"title":..., "issuer":..., "year":...}]')
    achievements = models.TextField("افتخارات و سوابق", blank=True)
    city = models.CharField("شهر", max_length=60, blank=True)
    instagram = models.CharField("اینستاگرام", max_length=60, blank=True)
    accepts_online = models.BooleanField("مربیگری آنلاین", default=True)
    is_public = models.BooleanField("نمایش عمومی", default=True)
    is_verified = models.BooleanField("تأییدشده توسط فیتوپیا", default=False)
    is_featured = models.BooleanField("مربی برتر (تبلیغ در اپ)", default=False)
    featured_rank = models.PositiveSmallIntegerField("ترتیب نمایش برتر", default=100)
    featured_until = models.DateField("نمایش برتر تا", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "پروفایل عمومی مربی"
        verbose_name_plural = "پروفایل‌های عمومی مربیان"

    def __str__(self):
        return f"{self.display_name} (@{self.handle})"


# ── پلن‌های اشتراک پنل مربی ───────────────────────────────────────
class CoachPlan(models.Model):
    name = models.CharField("نام پلن", max_length=80)
    code = models.SlugField("کد", max_length=40, unique=True)
    description = models.CharField("توضیح", max_length=255, blank=True)
    price = models.PositiveIntegerField("قیمت (تومان)", default=0)
    duration_days = models.PositiveIntegerField("مدت (روز)", default=30)
    student_limit = models.PositiveIntegerField("سقف شاگرد فعال", default=5, help_text="۰ یعنی نامحدود")
    features = models.JSONField("ویژگی‌ها", default=list, blank=True)
    is_free = models.BooleanField("پلن رایگان پیش‌فرض", default=False)
    is_active = models.BooleanField("قابل خرید", default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "price"]
        verbose_name = "پلن پنل مربی"
        verbose_name_plural = "پلن‌های پنل مربی"

    def __str__(self):
        return self.name


class CoachPlanSubscription(models.Model):
    SOURCES = [("purchase", "خرید"), ("admin", "اعطای مدیر"), ("gym", "از طرف باشگاه")]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="coach_plan_subscriptions")
    plan = models.ForeignKey(CoachPlan, on_delete=models.PROTECT, related_name="subscriptions")
    starts_at = models.DateTimeField("شروع")
    ends_at = models.DateTimeField("پایان", db_index=True)
    source = models.CharField(max_length=10, choices=SOURCES, default="purchase")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-ends_at"]
        verbose_name = "اشتراک پنل مربی"
        verbose_name_plural = "اشتراک‌های پنل مربی"


class CoachPlanPayment(models.Model):
    """تراکنش خرید پلن مربی؛ موفقیت فقط با verify سرور-به-سرور درگاه ثبت می‌شود."""
    STATUS = [("pending", "در انتظار"), ("paid", "پرداخت‌شده"), ("failed", "ناموفق"), ("expired", "منقضی"), ("cancelled", "لغوشده")]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="coach_plan_payments")
    plan = models.ForeignKey(CoachPlan, on_delete=models.PROTECT, related_name="payments")
    amount = models.PositiveIntegerField("مبلغ (تومان)")
    status = models.CharField(max_length=10, choices=STATUS, default="pending", db_index=True)
    provider = models.CharField(max_length=30)
    is_test = models.BooleanField(default=False)
    test_decision = models.CharField(max_length=10, blank=True, default="")
    authority = models.CharField(max_length=128, null=True, blank=True, unique=True)
    provider_ref = models.CharField(max_length=128, blank=True)
    subscription = models.OneToOneField(CoachPlanSubscription, null=True, blank=True, on_delete=models.PROTECT, related_name="payment")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "پرداخت پلن مربی"
        verbose_name_plural = "پرداخت‌های پلن مربی"


# ── گفتگوی مربی و شاگرد ──────────────────────────────────────────
class CoachConversation(models.Model):
    coach = models.ForeignKey("gym.GymCoach", on_delete=models.CASCADE, related_name="conversations")
    student = models.OneToOneField("gym_panel.CoachStudent", on_delete=models.CASCADE, related_name="conversation")
    last_message_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-last_message_at", "-id"]
        verbose_name = "گفتگوی مربی و شاگرد"
        verbose_name_plural = "گفتگوهای مربی و شاگرد"


class CoachMessage(models.Model):
    ROLES = [("coach", "مربی"), ("student", "شاگرد")]
    conversation = models.ForeignKey(CoachConversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    sender_role = models.CharField(max_length=10, choices=ROLES)
    text = models.TextField(max_length=2000)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["conversation", "created_at"])]


# ── کارت بانکی مربی، درخواست مربیگری از اپ و فیش واریز ─────────────────
class CoachBankCard(models.Model):
    """کارت بانکی مربی برای دریافت کارت‌به‌کارت از شاگردان (برای شاگردان مربی نمایش داده می‌شود)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="coach_bank_cards")
    card_number = models.CharField("شمارهٔ کارت", max_length=16)
    holder_name = models.CharField("نام دارندهٔ کارت", max_length=100)
    bank_code = models.CharField("بانک", max_length=30, blank=True)
    sheba = models.CharField("شبا", max_length=26, blank=True)
    is_default = models.BooleanField("پیش‌فرض", default=False)
    is_active = models.BooleanField("فعال", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_default", "-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "card_number"], name="unique_coach_card")]
        verbose_name = "کارت بانکی مربی"
        verbose_name_plural = "کارت‌های بانکی مربیان"


class CoachingRequest(models.Model):
    """درخواست برنامه از طرف کاربر اپ فیتوپیا برای یک مربی."""
    KINDS = [("training", "برنامهٔ تمرینی"), ("diet", "برنامهٔ غذایی"), ("both", "تمرینی و غذایی")]
    STATUS = [("pending", "در انتظار بررسی"), ("accepted", "پذیرفته شد"), ("rejected", "رد شد"), ("cancelled", "لغو شد")]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="coaching_requests")
    coach_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="incoming_coaching_requests")
    kind = models.CharField("نوع برنامه", max_length=10, choices=KINDS, default="training")
    goal = models.CharField("هدف", max_length=20, blank=True)
    message = models.TextField("توضیحات کاربر", blank=True, max_length=1500)
    status = models.CharField(max_length=10, choices=STATUS, default="pending", db_index=True)
    price = models.PositiveIntegerField("هزینهٔ تعیین‌شده (تومان)", null=True, blank=True)
    coach_note = models.TextField("پاسخ مربی", blank=True, max_length=1000)
    student = models.ForeignKey("gym_panel.CoachStudent", on_delete=models.SET_NULL, null=True, blank=True, related_name="requests")
    fee = models.ForeignKey("CoachFee", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "درخواست مربیگری"
        verbose_name_plural = "درخواست‌های مربیگری"


def upload_receipt(instance, filename):
    ext = filename.rsplit(".", 1)[-1].lower()[:5]
    return f"uploads/coach/receipts/{uuid.uuid4().hex}.{ext}"


class PaymentReceipt(models.Model):
    """فیش کارت‌به‌کارت که شاگرد آپلود می‌کند؛ با تأیید مربی به «پرداخت» تبدیل می‌شود."""
    STATUS = [("pending", "در انتظار تأیید"), ("approved", "تأیید شد"), ("rejected", "رد شد")]
    student = models.ForeignKey("gym_panel.CoachStudent", on_delete=models.CASCADE, related_name="receipts")
    fee = models.ForeignKey("CoachFee", on_delete=models.SET_NULL, null=True, blank=True, related_name="receipts")
    card = models.ForeignKey(CoachBankCard, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    amount = models.PositiveIntegerField("مبلغ (تومان)")
    paid_at = models.DateField("تاریخ واریز")
    ref_number = models.CharField("شمارهٔ پیگیری", max_length=40, blank=True)
    image = models.ImageField("تصویر فیش", upload_to=upload_receipt)
    note = models.CharField("توضیح شاگرد", max_length=255, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default="pending", db_index=True)
    coach_note = models.CharField("توضیح مربی", max_length=255, blank=True)
    payment = models.OneToOneField("CoachPayment", on_delete=models.SET_NULL, null=True, blank=True, related_name="receipt")
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "فیش واریز"
        verbose_name_plural = "فیش‌های واریز"
