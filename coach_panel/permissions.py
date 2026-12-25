"""دسترسی فقط مربی — پنل مربی."""
from rest_framework.permissions import BasePermission
from rest_framework.exceptions import PermissionDenied

from gym.models import GymCoach
from gym_panel.models import GymStaffAccess
from gym_panel.permissions import permitted_coach_profiles, unscoped_coach_grants


def _clean_gym_id(gym_id):
    if gym_id in (None, ""):
        return None
    try:
        return int(gym_id)
    except (TypeError, ValueError):
        raise PermissionDenied("شناسه باشگاه نامعتبر است.")


def get_coach_for_user(user, gym_id=None):
    profiles = permitted_coach_profiles(user, gym_id)
    return profiles[0] if profiles else None


def ensure_coach(user, gym_id=None):
    gym_id = _clean_gym_id(gym_id)
    coach = get_coach_for_user(user, gym_id)
    if coach:
        return coach
    grants = unscoped_coach_grants(user, gym_id)
    access = grants[0] if grants else None
    if not access:
        raise PermissionDenied("فقط مربی به پنل مربی دسترسی دارد.")
    coach, _ = GymCoach.objects.get_or_create(
        gym=access.gym,
        user=user,
        defaults={
            "full_name": user.full_name or user.username or "مربی",
            "specialty": "",
            "is_active": True,
        },
    )
    if not coach.is_active:
        raise PermissionDenied("پروفایل مربی غیرفعال است.")
    return coach


class IsCoachOnly(BasePermission):
    message = "دسترسی پنل مربی فقط برای مربی است."

    def has_permission(self, request, view):
        from .business import has_feature, required_feature
        if not (request.user and request.user.is_authenticated):
            return False
        if not getattr(request.user, "is_staff_user", False):
            return False
        gym_id = view.kwargs.get("gym_id")
        allowed = bool(permitted_coach_profiles(request.user, gym_id) or
                       unscoped_coach_grants(request.user, gym_id))
        if not allowed:
            return False
        route = request.resolver_match.url_name if request.resolver_match else ""
        if not has_feature(request.user, route):
            raise PermissionDenied({"detail": f"این قابلیت در پلن فعلی شما فعال نیست: {required_feature(route)}", "code": "feature_unavailable"})
        return True
