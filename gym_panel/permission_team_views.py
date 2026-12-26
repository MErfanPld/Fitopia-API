"""Owner-only, tenant-scoped permission team CRUD with explicit reconciliation."""
import unicodedata
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers, views
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied, ValidationError
from drf_spectacular.utils import extend_schema
from gym.models import Gym
from .models import GymPermissionTeam, GymStaffAccess, StaffPermission, AuditLog
from .permissions import IsUnscopedGymStaff, get_staff_access
from .permission_teams import set_assignment

def canonical_name(value):
    return " ".join(unicodedata.normalize("NFKC", value).translate(str.maketrans("يكى","یکی")).split()).casefold()

class PermissionTeamInput(serializers.Serializer):
    name = serializers.CharField(max_length=100, trim_whitespace=True)
    codes = serializers.ListField(child=serializers.ChoiceField(choices=[x[0] for x in StaffPermission.CODE_CHOICES]),
        allow_empty=True,max_length=len(StaffPermission.CODE_CHOICES))
    confirm_members = serializers.BooleanField(required=False,default=False)
    member_ids = serializers.ListField(child=serializers.IntegerField(min_value=1),required=False,max_length=500)
    expected_member_ids = serializers.ListField(child=serializers.IntegerField(min_value=1),required=False,max_length=500)
    def validate_name(self,value):
        if not canonical_name(value) or len(canonical_name(value))>150:
            raise serializers.ValidationError("نام معتبر و حداکثر صد کاراکتر وارد کنید.")
        return " ".join(value.split())
    def validate_member_ids(self,value):
        if len(value)!=len(set(value)):
            raise serializers.ValidationError("کارمند تکراری مجاز نیست.")
        return sorted(value)
    def validate_expected_member_ids(self,value):
        return sorted(set(value))
    def validate_codes(self,value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError("مجوز تکراری مجاز نیست.")
        return sorted(value)

class PermissionTeamOutput(serializers.ModelSerializer):
    member_count = serializers.SerializerMethodField()
    member_ids = serializers.SerializerMethodField()
    def get_member_ids(self,obj):
        return sorted(m.pk for m in obj.members.all() if m.gym_id==obj.gym_id and m.role!="owner")
    def get_member_count(self,obj):
        return len(self.get_member_ids(obj))
    class Meta:
        model=GymPermissionTeam
        fields=["id","name","codes","is_active","member_count","member_ids","created_at","updated_at"]

def owner_gym(request,gym_id,lock=False):
    access=get_staff_access(request.user,gym_id)
    if not access or access.role!="owner":
        raise PermissionDenied("مدیریت گروه مجوزها فقط برای مالک باشگاه مجاز است.")
    gym=get_object_or_404(Gym.objects.select_for_update() if lock else Gym.objects.all(),pk=gym_id)
    # Re-check after lock as role/membership may change concurrently.
    access=get_staff_access(request.user,gym_id)
    if not access or access.role!="owner":
        raise PermissionDenied("مدیریت گروه مجوزها فقط برای مالک باشگاه مجاز است.")
    return gym

def payload(team):
    return PermissionTeamOutput(team).data

def checked_members(gym, ids):
    members=list(GymStaffAccess.objects.select_for_update().filter(gym=gym,pk__in=ids).exclude(role="owner").order_by("pk"))
    if {m.pk for m in members}!=set(ids):
        raise ValidationError({"member_ids":"همه کارکنان باید متعلق به این باشگاه و غیرمالک باشند."})
    return members

def reconcile_members(gym,team,old_members,new_members,update_codes=False):
    old_ids={m.pk for m in old_members};new_ids={m.pk for m in new_members}
    GymStaffAccess.objects.filter(gym=gym,permission_team=team,pk__in=old_ids-new_ids).update(permission_team=None)
    for grant in new_members:
        if grant.pk not in old_ids or update_codes:
            set_assignment(grant,"team",team=team)
    return sorted(new_ids)

def audit(request,gym,action,team,metadata):
    AuditLog.objects.create(gym=gym,user=request.user,action=action,object_type="GymPermissionTeam",
        object_id=str(team.pk),metadata=metadata)

@extend_schema(tags=["gym-mgmt-permission-teams"])
class PermissionTeamListCreateView(views.APIView):
    permission_classes=[IsUnscopedGymStaff]
    @extend_schema(responses=PermissionTeamOutput(many=True))
    def get(self,request,gym_id):
        gym=owner_gym(request,gym_id)
        rows=GymPermissionTeam.objects.filter(gym=gym,is_active=True).prefetch_related("members")
        return Response(PermissionTeamOutput(rows,many=True).data)

    @extend_schema(request=PermissionTeamInput,responses={201:PermissionTeamOutput})
    @transaction.atomic
    def post(self,request,gym_id):
        gym=owner_gym(request,gym_id,lock=True)
        s=PermissionTeamInput(data=request.data);s.is_valid(raise_exception=True)
        data=s.validated_data
        key=canonical_name(data["name"])
        if GymPermissionTeam.objects.filter(gym=gym,name_key=key).exists():
            raise ValidationError({"name":"این نام از قبل ثبت شده است (حتی در سوابق گروه‌های بایگانی)."})
        ids=data.get("member_ids",[])
        if ids and not data.get("confirm_members",False):
            raise ValidationError({"confirm_members":"تخصیص گروه به کارکنان نیازمند تأیید است."})
        members=checked_members(gym,ids)
        team=GymPermissionTeam.objects.create(gym=gym,name=data["name"],name_key=key,codes=data["codes"])
        reconcile_members(gym,team,[],members)
        audit(request,gym,"permission_team.create",team,{"name":team.name,"codes":team.codes,"member_ids":ids})
        return Response(payload(team),status=201)

@extend_schema(tags=["gym-mgmt-permission-teams"])
class PermissionTeamDetailView(views.APIView):
    permission_classes=[IsUnscopedGymStaff]
    @extend_schema(responses=PermissionTeamOutput)
    def get(self,request,gym_id,pk):
        gym=owner_gym(request,gym_id)
        return Response(payload(get_object_or_404(GymPermissionTeam,gym=gym,pk=pk,is_active=True)))

    @extend_schema(request=PermissionTeamInput,responses=PermissionTeamOutput)
    @transaction.atomic
    def patch(self,request,gym_id,pk):
        gym=owner_gym(request,gym_id,lock=True)
        team=get_object_or_404(GymPermissionTeam.objects.select_for_update(),gym=gym,pk=pk,is_active=True)
        s=PermissionTeamInput(data=request.data,partial=True);s.is_valid(raise_exception=True)
        data=s.validated_data
        name=data.get("name",team.name);key=canonical_name(name);codes=data.get("codes",team.codes)
        if GymPermissionTeam.objects.filter(gym=gym,name_key=key).exclude(pk=team.pk).exists():
            raise ValidationError({"name":"این نام از قبل ثبت شده است."})
        members=list(team.members.select_for_update().filter(gym=gym).exclude(role="owner").order_by("pk"))
        old_ids=[m.pk for m in members]
        if "member_ids" in data:
            if "expected_member_ids" not in data or data["expected_member_ids"]!=old_ids:
                raise ValidationError({"expected_member_ids":"ترکیب اعضای گروه تغییر کرده؛ فهرست را تازه‌سازی کنید."})
            new_members=checked_members(gym,data["member_ids"])
        else:
            new_members=members
        new_ids=[m.pk for m in new_members]
        changed=old_ids!=new_ids or (codes!=team.codes and bool(members))
        if changed and not data.get("confirm_members",False):
            raise ValidationError({"confirm_members":"تغییر مجوزها یا ترکیب کارکنان نیازمند تأیید است."})
        old_codes=team.codes[:];old_name=team.name
        team.name=name;team.name_key=key;team.codes=codes
        team.save(update_fields=["name","name_key","codes","updated_at"])
        reconcile_members(gym,team,members,new_members,update_codes=codes!=old_codes)
        audit(request,gym,"permission_team.update",team,{"old_name":old_name,"name":name,
              "old_codes":old_codes,"codes":codes,"old_member_ids":old_ids,"member_ids":new_ids})
        return Response(payload(team))

    @transaction.atomic
    def delete(self,request,gym_id,pk):
        gym=owner_gym(request,gym_id,lock=True)
        team=get_object_or_404(GymPermissionTeam.objects.select_for_update(),gym=gym,pk=pk,is_active=True)
        # Preserve member permissions exactly; an archive is not a revocation.
        ids=list(team.members.filter(gym=gym).values_list("pk",flat=True))
        team.members.filter(gym=gym).update(permission_team=None)
        team.is_active=False
        team.save(update_fields=["is_active","updated_at"])
        audit(request,gym,"permission_team.archive",team,{"name":team.name,"codes":team.codes,"member_ids":ids})
        return Response(status=204)
