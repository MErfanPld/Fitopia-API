from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect


def platform_staff_required(view_func):
    """فقط is_staff یا is_superuser (ادمین اصلی پلتفرم)."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        user = request.user
        if not user.is_authenticated:
            return redirect("platform_admin:login")
        if not user.is_active or not (user.is_staff or user.is_superuser):
            messages.error(request, "دسترسی فقط برای ادمین اصلی فیتوپیا است.")
            return redirect("platform_admin:login")
        response = view_func(request, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response

    return _wrapped
