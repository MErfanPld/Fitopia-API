from django.utils import timezone


def panel_badges(request):
    """شمارنده‌های منوی کناری (فقط برای ادمین پلتفرم)."""
    user = getattr(request, "user", None)
    if not (user and user.is_authenticated and user.is_staff):
        return {}
    from gym_panel.models import GymChangeRequest
    return {
        "nav_pending_tickets": GymChangeRequest.objects.filter(status="pending").count(),
        "nav_today": timezone.localdate(),
    }
