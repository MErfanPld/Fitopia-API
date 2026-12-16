from django.contrib import admin

from .models import GymPartnershipRequest, LandingSettings, Partner, Testimonial


@admin.register(LandingSettings)
class LandingSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        ("آموزش اپ", {"fields": ("tutorial_video", "tutorial_url")}),
        ("راه‌های تماس", {"fields": ("contact_phone", "contact_email", "address")}),
        ("شبکه‌های اجتماعی", {"fields": ("instagram_url", "telegram_url", "x_url", "linkedin_url")}),
        ("نماد اعتماد", {"fields": ("enamad_url", "enamad_image_url")}),
        ("آمار", {"fields": ("show_stats", "stat_gyms", "stat_users", "stat_active_subscriptions", "stat_visits"),
                  "description": "فیلد خالی = عدد واقعی از دیتابیس. فقط آمار واقعی وارد کنید."}),
        ("باشگاه‌های همکار", {"fields": ("show_partner_gyms_auto",)}),
    )

    def has_add_permission(self, request):
        return not LandingSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Testimonial)
class TestimonialAdmin(admin.ModelAdmin):
    list_display = ("name", "role", "is_active", "order")
    list_editable = ("is_active", "order")


@admin.register(Partner)
class PartnerAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active", "order")
    list_editable = ("is_active", "order")


@admin.register(GymPartnershipRequest)
class GymPartnershipRequestAdmin(admin.ModelAdmin):
    list_display = ("gym_name", "owner_name", "phone", "city", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("gym_name", "owner_name", "phone", "city")
    readonly_fields = ("gym_name", "owner_name", "phone", "city", "address", "message", "created_at")
