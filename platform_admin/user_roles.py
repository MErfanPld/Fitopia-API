"""Role directory and gym membership editor, without changing user credentials."""
from django import forms
from django.contrib.admin.models import LogEntry, ADDITION, CHANGE
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from gym.models import Gym, GymSportUnit, GymCoach
from gym_panel.models import GymStaffAccess, StaffPermission
from gym_panel.permissions import ROLE_DEFAULTS, effective_permission_codes, inherits_role_defaults
from gym_panel.permission_teams import gym_owner_setup_in_progress
from coach_panel.models import CoachProfile
from subscriptions.models import UserSubscription

User = get_user_model()
TABS = (
    ("", "همه", "people"),
    ("owner", "باشگاه‌داران", "building"),
    ("customer", "کاربران", "person"),
    ("coach", "مربی‌ها", "person-workspace"),
    ("employee", "کارکنان باشگاه", "person-badge"),
    ("staff", "ادمین‌ها", "shield-lock"),
)

def directory_queryset(qs):
    # Directory lists actual relationships, including revoked/expired ones;
    # operational permissions and visible active status remain independent.
    valid = GymStaffAccess.objects.filter(user=OuterRef("pk"))
    return qs.annotate(
        directory_owner=Exists(valid.filter(role="owner")),
        directory_employee=Exists(valid.exclude(role="owner")),
        directory_coach_role=Exists(valid.filter(role="coach")),
        directory_coach_profile=Exists(GymCoach.objects.filter(user=OuterRef("pk"), is_active=True)),
        directory_public_coach=Exists(CoachProfile.objects.filter(user=OuterRef("pk"))),
        directory_athlete=Exists(UserSubscription.objects.filter(user=OuterRef("pk"))),
    )

def directory_rule(role):
    admin = Q(is_staff=True) | Q(is_superuser=True)
    owner = Q(directory_owner=True)
    employee = Q(directory_employee=True)
    coach = Q(directory_coach_role=True) | Q(directory_coach_profile=True) | Q(directory_public_coach=True)
    return {
        "staff": admin, "owner": owner, "employee": employee, "coach": coach,
        # A regular account is an app user even before buying a plan; a
        # multi-role account with subscription history is also an app user.
        "customer": ~(admin | owner | employee | coach) | Q(directory_athlete=True),
    }[role]

def eligible(user):
    return user.is_active and not (user.is_staff or user.is_superuser)

class UnitChoice(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.sport.name} · {obj.get_gender_display()}"

# Directly mapped to the unit-aware guards in tokens.staff_views,
# gym_panel.fitopia_views and gym_panel.sport_unit_views. All legacy direct
# gym operations remain unavailable to unit-scoped employees.
SCOPED_OPERATIONS = (
    ("پذیرش کد ورود فیتوپیا", {"attendance.create"}),
    ("مراجعات فیتوپیا (نام و موبایل)", {"attendance.view"}),
    ("خلاصه مالی و وضعیت تسویه فیتوپیا (فقط واحدهای مجاز)", {"finance.view"}),
    ("مشاهده تنظیمات واحد", {"offering.manage","finance.view","attendance.view","attendance.create"}),
    ("ویرایش تنظیمات عملیاتی واحد", {"offering.manage"}),
)

def scoped_operation_status(access):
    codes=effective_permission_codes(access)
    day=timezone.localdate()
    active=bool(access.is_active and access.user.is_active and access.user.is_staff_user
        and (not access.start_date or access.start_date<=day) and (not access.end_date or access.end_date>=day))
    active_units=access.sport_units.filter(gym_id=access.gym_id,is_active=True).exists()
    return [(label, active and active_units and bool(codes & required)) for label,required in SCOPED_OPERATIONS]

class MembershipForm(forms.Form):
    role = forms.ChoiceField(label="نقش در باشگاه", choices=GymStaffAccess.ROLE_CHOICES,
                             widget=forms.Select(attrs={"class": "form-select"}))
    is_active = forms.BooleanField(label="دسترسی فعال", required=False, initial=True,
                                   widget=forms.CheckboxInput(attrs={"class": "form-check-input"}))
    use_role_defaults = forms.ChoiceField(label="نوع مجوز", choices=[("default","پیش‌فرض نقش"), ("custom","مجوزهای سفارشی")],
                                         initial="default", widget=forms.Select(attrs={"class":"form-select"}))
    permissions = forms.MultipleChoiceField(label="مجوزهای سفارشی", required=False, choices=StaffPermission.CODE_CHOICES,
                                            widget=forms.CheckboxSelectMultiple)
    sport_units = UnitChoice(label="واحدهای ورزشی مجاز", queryset=GymSportUnit.objects.none(), required=False,
                             widget=forms.CheckboxSelectMultiple)
    def __init__(self,*args,gym,access=None,**kwargs):
        self.gym = gym
        self.access = access
        if access:
            kwargs.setdefault("initial", {
                "role": access.role, "is_active":access.is_active,
                "use_role_defaults":"default" if inherits_role_defaults(access) or access.role == "owner" else "custom",
                "permissions":list(access.permissions.values_list("code",flat=True)) if access.role!="owner" else [],
                "sport_units":list(access.sport_units.values_list("pk",flat=True)) if access.role!="owner" else [],
            })
        super().__init__(*args,**kwargs)
        # Keep previously assigned inactive units visible (but do not count
        # them toward the active requirement).
        choices = GymSportUnit.objects.filter(gym=gym)
        self.fields["sport_units"].queryset = choices.select_related("sport").order_by("sport__name","gender")
        self.default_roles = [
            (label, [title for code,title in StaffPermission.CODE_CHOICES if code in ROLE_DEFAULTS[role]])
            for role,label in GymStaffAccess.ROLE_CHOICES
        ]
        self.effective = [label for code,label in StaffPermission.CODE_CHOICES if code in effective_permission_codes(access)]
        self.scoped = gym.sport_units_enabled
        self.scoped_status = scoped_operation_status(access) if access and gym.sport_units_enabled and access.role!="owner" else []

    def clean(self):
        data = super().clean()
        role = data.get("role")
        if not role:
            return data
        units = data.get("sport_units")
        permissions = data.get("permissions")
        use_defaults = data.get("use_role_defaults") == "default"
        if role == "owner":
            # Owner access is always full; don't silently turn former custom
            # permissions into latent restrictions on a later role change.
            if permissions:
                self.add_error("permissions","مالک به همه مجوزها دسترسی دارد؛ فهرست سفارشی را خالی بگذارید.")
            if units:
                self.add_error("sport_units","مالک به همه واحدها دسترسی دارد؛ واحد مشخص انتخاب نکنید.")
        elif use_defaults and permissions:
            self.add_error("permissions","در حالت پیش‌فرض نقش، مجوز سفارشی انتخاب نکنید.")
        pending=gym_owner_setup_in_progress(self.gym)
        selected=list(units) if units is not None else []
        requires_units=self.gym.sport_units_enabled or bool(getattr(self.access,"onboarding_unit_scope",False)) or (pending and not self.access)
        if role != "owner" and data.get("is_active") and requires_units and not any(
            u.is_active or (not self.gym.sport_units_enabled and getattr(u,"owner_setup_pending",False)) for u in selected):
            self.add_error("sport_units","در باشگاه تفکیکی یا در حال راه‌اندازی، حداقل یک واحد مجاز برای کارمند لازم است.")
        return data

    def save(self,user,actor):
        if not self.is_valid():
            raise ValueError("Invalid membership form")
        data=self.cleaned_data
        # Shared lock order with the gym editor and unit activation.
        with transaction.atomic():
            gym=Gym.objects.select_for_update().get(pk=self.gym.pk)
            user=User.objects.select_for_update().get(pk=user.pk)
            current=GymStaffAccess.objects.select_for_update().filter(gym=gym,user=user).first()
            if not eligible(user):
                raise ValidationError("این حساب برای اتصال به باشگاه مجاز نیست.")
            if self.access and (not current or current.pk != self.access.pk):
                raise ValidationError("دسترسی تغییر کرده؛ صفحه را تازه‌سازی کنید.")
            if not self.access and current:
                raise ValidationError("دسترسی از قبل وجود دارد؛ از بخش ویرایش استفاده کنید.")
            ids=list(data["sport_units"].values_list("pk",flat=True))
            locked_units=GymSportUnit.objects.select_for_update().filter(gym=gym,pk__in=ids)
            if set(locked_units.values_list("pk",flat=True)) != set(ids):
                raise ValidationError("بخش ورزشی نامعتبر است.")
            selected=list(locked_units)
            pending_selected=any(getattr(u,"owner_setup_pending",False) for u in selected)
            pending=gym_owner_setup_in_progress(gym)
            requires_units=gym.sport_units_enabled or bool(getattr(current,"onboarding_unit_scope",False)) or (pending and current is None)
            if data["role"]!="owner" and data["is_active"] and requires_units and not any(
                u.is_active or (not gym.sport_units_enabled and getattr(u,"owner_setup_pending",False)) for u in selected):
                raise ValidationError("حداقل یک بخش مجاز برای کارمند لازم است.")
            access=current or GymStaffAccess(user=user,gym=gym)
            access.role=data["role"]
            if (hasattr(access,"onboarding_unit_scope") and access.role!="owner"
                and not gym.sport_units_enabled and (pending_selected or (current is None and pending))):
                access.onboarding_unit_scope=True
            access.is_active=data["is_active"]
            access.use_role_defaults=(access.role == "owner" or data["use_role_defaults"]=="default")
            if access.permission_team_id and (access.use_role_defaults or set(access.permission_team.codes)!=set(data["permissions"])):
                access.permission_team=None
            access.save()
            access.permissions.exclude(code__in=data["permissions"]).delete()
            StaffPermission.objects.bulk_create(
                [StaffPermission(staff_access=access,code=code) for code in data["permissions"]],
                ignore_conflicts=True,
            )
            access.sport_units.set(ids)
            if not user.is_staff_user:
                user.is_staff_user=True
                user.save(update_fields=["is_staff_user"])
            LogEntry.objects.log_actions(user_id=actor.pk,queryset=GymStaffAccess.objects.filter(pk=access.pk),
                                         action_flag=CHANGE if current else ADDITION,change_message="تنظیم نقش، مجوزها و واحدهای ورزشی")
            return access
