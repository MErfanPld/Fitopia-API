"""Shared helpers for owner permission teams and explicit grant updates."""
from django.db import transaction
from rest_framework.exceptions import ValidationError
from .models import GymPermissionTeam, GymStaffAccess, StaffPermission
from .permissions import ROLE_DEFAULTS

def gym_owner_setup_in_progress(gym):
    """Pending units and an unfinished owner unit→employee stage must not
    grant new employees broad legacy access (even if initially inactive).
    The schema is supplied by the independent additive onboarding migration.
    """
    if gym.sport_units_enabled:
        return False
    if any(getattr(unit,"owner_setup_pending",False) for unit in gym.sport_units.all()):
        return True
    return any(getattr(owner,"units_completed_at",None) and not getattr(owner,"employees_completed_at",None)
               for owner in GymStaffAccess.objects.filter(gym=gym,role="owner",is_active=True))

def active_team(gym_id, team_id):
    team = GymPermissionTeam.objects.filter(pk=team_id, gym_id=gym_id, is_active=True).first()
    if not team:
        raise ValidationError({"permission_team_id": "گروه فعال و متعلق به این باشگاه انتخاب کنید."})
    return team

def assignment_codes(role, mode, codes, team):
    if mode == "default":
        return ROLE_DEFAULTS.get(role, set())
    if mode == "team":
        return set(team.codes)
    return set(codes)

def set_assignment(access, mode, codes=(), team=None):
    """Materialize exact codes in legacy rows while holding a gym transaction
    lock. No role/unit/account changes. Existing custom grants remain valid.
    """
    if access.role == "owner":
        if mode != "default":
            raise ValidationError("مالک همواره تمام مجوزهای باشگاه را دارد.")
        team=None
    if mode == "team" and (team is None or team.gym_id != access.gym_id or not team.is_active):
        raise ValidationError({"permission_team_id":"گروه مجاز نیست."})
    defaults = mode == "default"
    rows = sorted(assignment_codes(access.role,mode,codes,team)) if not defaults else []
    # The role's effective permissions are known to the server, not trusted
    # from a caller-supplied redundant set.
    access.permission_team = team if mode == "team" else None
    access.use_role_defaults = defaults
    access.save(update_fields=["permission_team","use_role_defaults"])
    access.permissions.exclude(code__in=rows).delete()
    StaffPermission.objects.bulk_create(
        [StaffPermission(staff_access=access, code=code) for code in rows],
        ignore_conflicts=True,
    )
    return access
