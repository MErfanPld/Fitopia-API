from django.utils import timezone


def panel_badges(request):
    """شمارنده‌های منوی کناری (فقط برای ادمین پلتفرم)."""
    user = getattr(request, "user", None)
    if not (user and user.is_authenticated and user.is_staff):
        return {}
    from gym_panel.models import GymChangeRequest
    return {
        "nav_pending_tickets": GymChangeRequest.objects.filter(status="pending").count(),
        "nav_open_support": _count_open_support(),
        "nav_new_partnerships": _count_new_partnerships(),
        "nav_today": timezone.localdate(),
    }


def _count_open_support():
    from accounts.models import SupportTicket

    return SupportTicket.objects.filter(status="open").count()


def _count_new_partnerships():
    from landing.models import GymPartnershipRequest

    return GymPartnershipRequest.objects.filter(status="new").count()
