from django.contrib import admin
from .models import *


@admin.register(SportCategory)
class SportCategoryAdmin(admin.ModelAdmin):
    list_display = ("title", "slug")
    search_fields = ("title",)

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions

    def has_delete_permission(self, request, obj=None):
        if obj is not None and (obj.sports.filter(visits__isnull=False).exists() or obj.sports.filter(gym_units__isnull=False).exists()):
            return False
        return super().has_delete_permission(request, obj)


@admin.register(Sport)
class SportAdmin(admin.ModelAdmin):
    list_display = ("name", "category")
    list_filter = ("category",)
    search_fields = ("name",)


class GymPriceInline(admin.TabularInline):
    model = GymPrice
    extra = 1


class GymImageInline(admin.TabularInline):
    model = GymImage
    extra = 1


class GymVideoInline(admin.TabularInline):
    model = GymVideo
    extra = 1


class GymBannerInline(admin.TabularInline):
    model = GymBanner
    extra = 1


class GymCoachInline(admin.TabularInline):
    model = GymCoach
    extra = 1
    fields = ("full_name", "user", "specialty", "is_active", "image")


class GymReviewInline(admin.TabularInline):
    model = GymReview
    extra = 0


class GymDayHoursInline(admin.TabularInline):
    model = GymDayHours
    extra = 0
    verbose_name = "ساعت یا تعطیلی استثنایی"
    verbose_name_plural = "ساعات و تعطیلی‌های استثنایی روزانه"


class GymPeakWindowInline(admin.TabularInline):
    model = GymPeakWindow
    extra = 0
    verbose_name = "بازه کم‌تردد"
    verbose_name_plural = "بازه‌های کم‌تردد (تعرفه تسویه)"


@admin.register(Gym)
class GymAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "kind",
        "phone",
        "is_popular",
        "popularity_score",
    )
    search_fields = ("name", "phone", "address")
    list_filter = ("gender", "is_open", "is_popular", "kind")
    fieldsets = (
        ("اطلاعات پایه", {"fields": ("name", "kind", "gender", "description", "rules", "cover_image")} ),
        ("تماس و موقعیت", {"fields": ("address", ("phone", "phone_secondary"), "primary_contact", ("latitude", "longitude"), "website", "instagram", "telegram", "whatsapp")} ),
        ("رشته‌ها و امکانات", {"fields": ("sports", "facilities")} ),
        ("ساعت و تعرفه تسویه آقایان", {"fields": ("men_work_days", ("men_open_time", "men_close_time"), "men_visit_price", ("men_off_peak_price", "men_off_peak_price_2")), "description": "روزها: ۶ شنبه، ۰ یکشنبه تا ۵ جمعه. مبالغ به تومان؛ خالی = استفاده از تنظیمات قبلی."}),
        ("ساعت و تعرفه تسویه بانوان", {"fields": ("women_work_days", ("women_open_time", "women_close_time"), "women_visit_price", ("women_off_peak_price", "women_off_peak_price_2")), "description": "روزها: ۶ شنبه، ۰ یکشنبه تا ۵ جمعه. مبالغ به تومان؛ خالی = استفاده از تنظیمات قبلی."}),
        ("تنظیمات مشترک قدیمی / پشتیبان", {"fields": ("working_hours", "work_days", ("open_time", "close_time"), "agreed_visit_price", "off_peak_percent", "off_peak_price"), "classes": ("collapse",)}),
        ("نمایش و وضعیت", {"fields": ("is_open", "is_popular", "popularity_score")} ),
    )

    filter_horizontal = (
        "sports",
        "facilities",
    )

    def get_actions(self, request):
        actions = super().get_actions(request)
        # Avoid cascading historical visits and settled payments in bulk.
        actions.pop("delete_selected", None)
        return actions

    def has_delete_permission(self, request, obj=None):
        if obj is not None and any(manager.exists() for manager in (obj.payouts, obj.weekly_settlements, obj.visits, obj.tokens, obj.customers)):
            return False
        return super().has_delete_permission(request, obj)

    inlines = [
        GymDayHoursInline,
        GymPeakWindowInline,
        GymPriceInline,
        GymImageInline,
        GymVideoInline,
        GymBannerInline,
        GymCoachInline,
        GymReviewInline,
    ]


admin.site.register(GymFacility)

# مربی‌ها به‌صورت مستقل (لینک user / is_active)
from . import admin_coach  # noqa: E402,F401
