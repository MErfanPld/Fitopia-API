from django.contrib import admin

# Register your models here.


from django.utils import timezone as _tz  # noqa: E402

from .models import SupportTicket  # noqa: E402


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = ("id", "subject", "user", "status", "created_at", "replied_at")
    list_filter = ("status",)
    search_fields = ("subject", "message", "user__phone_number", "user__full_name")
    readonly_fields = ("user", "subject", "message", "created_at", "replied_at")

    def save_model(self, request, obj, form, change):
        # نوشتن پاسخ ⇒ وضعیت «پاسخ داده‌شده» و ثبت زمان
        if change and "admin_reply" in form.changed_data and obj.admin_reply.strip():
            obj.replied_at = _tz.now()
            if obj.status == "open":
                obj.status = "answered"
        super().save_model(request, obj, form, change)
