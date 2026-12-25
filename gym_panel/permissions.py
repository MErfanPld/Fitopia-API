from django.db.models import Q
from django.utils import timezone
from rest_framework.permissions import BasePermission
from .models import GymStaffAccess, StaffPermission
from gym.sport_units import access_is_unit_scoped

ROLE_DEFAULTS = {
    "owner": {c[0] for c in StaffPermission.CODE_CHOICES},
    "manager": {
        "customer.view", "customer.create", "customer.update",
        "course.view", "course.create", "course.update", "course.enroll",
        "attendance.view", "attendance.create",
        "finance.view", "finance.create", "finance.report",
        "employee.view", "offering.manage",
    },
    "receptionist": {
        "customer.view", "customer.create", "customer.update",
        "course.view", "course.enroll",
        "attendance.view", "attendance.create",
        "finance.create",
    },
    "accountant": {
        "customer.view",
        "finance.view", "finance.create", "finance.update", "finance.report", "finance.refund",
    },
    "coach": {
        "customer.view",
        "course.view", "course.update",
        "attendance.view", "attendance.create",
    },
    "staff": {
        "customer.view", "attendance.view", "attendance.create",
    },
}


class IsGymStaff(BasePermission):
    message = "شما دسترسی باشگاه‌داری ندارید."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_active
            and getattr(request.user, "is_staff_user", False)
        )


class IsUnscopedGymStaff(IsGymStaff):
    """Legacy gym CRUD has no unit dimension; deny before serializer lookup."""
    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        gym_id = view.kwargs.get("gym_id")
        if gym_id is None:
            return True
        access = get_staff_access(request.user, gym_id)
        return bool(access and not access_is_unit_scoped(access))


def active_staff_accesses(user):
    """All currently valid access grants; an inactive or time-expired grant is never enough."""
    if not (getattr(user, "is_authenticated", False)
            and getattr(user, "is_active", False)
            and getattr(user, "is_staff_user", False)):
        return GymStaffAccess.objects.none()
    day = timezone.localdate()
    return GymStaffAccess.objects.filter(user=user, is_active=True).filter(
        Q(start_date__isnull=True) | Q(start_date__lte=day),
        Q(end_date__isnull=True) | Q(end_date__gte=day),
    )


def has_gym_access(user, gym_id):
    return active_staff_accesses(user).filter(gym_id=gym_id).exists()


def get_staff_access(user, gym_id):
    return active_staff_accesses(user).filter(gym_id=gym_id).first()


def explicit_permission_codes(access):
    return {p.code for p in access.permissions.all()} if access else set()


def inherits_role_defaults(access):
    # Old grants or native-admin grants with explicit rows remain custom even if
    # their default flag is True. Empty custom sets are distinguishable.
    return bool(access and access.use_role_defaults and not explicit_permission_codes(access))


def effective_permission_codes(access):
    if not access:
        return set()
    if access.role == "owner":
        return set(ROLE_DEFAULTS["owner"])
    explicit = explicit_permission_codes(access)
    if explicit or not access.use_role_defaults:
        return explicit & set(ROLE_DEFAULTS["owner"])
    return set(ROLE_DEFAULTS.get(access.role, set()))


def user_has_perm(user, gym_id, code, *, unit_scoped=False):
    access = get_staff_access(user, gym_id)
    if access and not unit_scoped and access_is_unit_scoped(access):
        # Until each route explicitly scopes rows by sport and gender, deny it.
        return False
    return code in effective_permission_codes(access)



def coach_profile_allowed(user, coach):
    """Coach tables do not carry a sport+gender unit; never grant a broad
    coach view just because a scoped or revoked employee has a linked profile."""
    from gym.models import Gym
    if not getattr(user, "is_active", False) or not getattr(user, "is_staff_user", False):
        return False
    if GymStaffAccess.objects.filter(user=user, gym_id=coach.gym_id).exists():
        return user_has_perm(user, coach.gym_id, "course.view")
    # Legacy independent coach profiles without a gym staff row are valid
    # only in legacy gyms. Preserve that existing business flow.
    return not Gym.objects.filter(pk=coach.gym_id, sport_units_enabled=True).exists()


def permitted_coach_profiles(user, gym_id=None):
    from gym.models import GymCoach
    qs = GymCoach.objects.filter(user=user, is_active=True).select_related("gym", "user")
    if gym_id is not None:
        qs = qs.filter(gym_id=gym_id)
    return [coach for coach in qs if coach_profile_allowed(user, coach)]


def unscoped_coach_grants(user, gym_id=None):
    qs = active_staff_accesses(user).filter(role="coach").select_related("gym")
    if gym_id is not None:
        qs = qs.filter(gym_id=gym_id)
    return [grant for grant in qs if user_has_perm(user, grant.gym_id, "course.view")]


class HasGymPermission(BasePermission):
    message = "شما مجوز انجام این عملیات را ندارید."

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if not getattr(request.user, "is_staff_user", False):
            return False
        gym_id = view.kwargs.get("gym_id")
        if gym_id is None:
            return True
        code = getattr(view, "required_permission", None)
        if not code:
            return has_gym_access(request.user, gym_id)
        return user_has_perm(request.user, gym_id, code)
