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
        if not (user.is_staff or user.is_superuser):
            messages.error(request, "دسترسی فقط برای ادمین اصلی فیتوپیا است.")
            return redirect("platform_admin:login")
        return view_func(request, *args, **kwargs)

    return _wrapped
