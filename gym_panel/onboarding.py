"""Persisted owner setup; negotiated unit pricing and activation are platform-only."""
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, views
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken, BlacklistedToken
from accounts.authentication import SessionRefreshToken
from gym.models import Gym, GymSportUnit
from gym.sport_units import unit_payload
from .models import GymOwnerTerms, GymStaffAccess, GymChangeRequest, AuditLog
from .permissions import active_staff_accesses

def current_terms():
    return GymOwnerTerms.objects.order_by('-id').first()

def owner_access(user, gym_id):
    return active_staff_accesses(user).select_related('gym').filter(gym_id=gym_id, role='owner').first()

def stage(access, terms):
    if not terms or not terms.body.strip():
        return 'terms_unavailable'
    account = GymStaffAccess.objects.filter(user_id=access.user_id, role='owner')
    if access.accepted_terms_version != terms.version and not account.filter(accepted_terms_version=terms.version).exists():
        return 'terms'
    if not access.onboarding_password_set_at and not account.filter(onboarding_password_set_at__isnull=False).exists():
        return 'password'
    if not access.profile_completed_at:
        return 'profile'
    if not access.units_completed_at:
        return 'units'
    if not access.employees_completed_at:
        return 'employees'
    return 'complete'

class UnitDraftSerializer(serializers.Serializer):
    sport_id = serializers.IntegerField(min_value=1)
    gender = serializers.ChoiceField(choices=('male', 'female'))
    work_days = serializers.CharField(max_length=20)
    open_time = serializers.TimeField()
    close_time = serializers.TimeField()
    manager_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    manager_phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default='')
    session_price = serializers.IntegerField(min_value=0, max_value=2147483647, required=False, allow_null=True)
    monthly_price = serializers.IntegerField(min_value=0, max_value=2147483647, required=False, allow_null=True)
    quarterly_price = serializers.IntegerField(min_value=0, max_value=2147483647, required=False, allow_null=True)
    yearly_price = serializers.IntegerField(min_value=0, max_value=2147483647, required=False, allow_null=True)
    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError('اطلاعات واحد نامعتبر است.')
        extra = set(data) - set(self.fields)
        if extra:
            raise serializers.ValidationError({k: 'این تنظیم فقط توسط ادمین فیتوپیا قابل تغییر است.' for k in extra})
        return super().to_internal_value(data)

class UnitsActionSerializer(serializers.Serializer):
    units = UnitDraftSerializer(many=True, max_length=100)

class EmployeesActionSerializer(serializers.Serializer):
    skip = serializers.BooleanField()

class OwnerOnboardingView(views.APIView):
    permission_classes = [IsAuthenticated]

    def _response(self, access, terms, *, tokens=None):
        current = stage(access, terms)
        g = access.gym
        response = {
            'stage': current,
            'terms': {'version': terms.version, 'body': terms.body} if terms and terms.body.strip() else None,
            'gym_name': g.name,
            'reauthenticate': False,
        }
        if tokens:
            response['tokens'] = tokens
        if current == 'profile':
            # Avoid public endpoint fallback or allowing a blank client form to overwrite current data.
            response['profile'] = {k: getattr(g, k) for k in ('name','address','latitude','longitude','description','phone','whatsapp','working_hours','telegram','instagram','website','rules')}
        if current in ('units','employees'):
            response.update(
                sports=list(g.sports.order_by('name').values('id','name')),
                genders=list(g.schedule_genders()),
                units=[unit_payload(unit, staff=True) for unit in g.sport_units.select_related('sport','gym')],
                explicit_mode=g.sport_units_enabled,
            )
        if current == 'employees':
            response['employee_count'] = GymStaffAccess.objects.filter(gym=g,is_active=True).exclude(role='owner').count()
        result = Response(response)
        result["Cache-Control"] = "no-store"
        return result

    def get(self, request, gym_id):
        access = owner_access(request.user, gym_id)
        if not access:
            return Response({'detail': 'دسترسی مالک باشگاه ندارید.'}, status=403)
        return self._response(access, current_terms())

    def post(self, request, gym_id):
        tokens = None
        with transaction.atomic():
            # Parent gym lock serializes draft creation with platform activation/edits.
            if not owner_access(request.user, gym_id):
                return Response({'detail': 'دسترسی مالک باشگاه ندارید.'}, status=403)
            gym = Gym.objects.select_for_update().get(pk=gym_id)
            user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
            if user.credential_version != request.user.credential_version:
                return Response({'detail':'نشست قبلی باطل شده است؛ دوباره وارد شوید.'},status=401)
            access = active_staff_accesses(user).select_for_update().filter(gym=gym, role='owner').first()
            if not access:
                return Response({'detail': 'دسترسی مالک باشگاه ندارید.'}, status=403)
            access.gym = gym
            terms = current_terms()
            current = stage(access, terms)
            action = request.data.get('action')
            if action != current:
                return Response({'detail': 'این مرحله در حال حاضر قابل ثبت نیست.'}, status=409)
            if action == 'terms':
                if request.data.get('accepted') is not True or request.data.get('version') != terms.version:
                    return Response({'detail': 'پذیرش نسخهٔ جاری قوانین الزامی است.'}, status=400)
                GymStaffAccess.objects.filter(user=user, role='owner', is_active=True).update(
                    accepted_terms_version=terms.version, terms_accepted_at=timezone.now())
                access.refresh_from_db()
            elif action == 'password':
                new_password = request.data.get('new_password')
                if not isinstance(new_password, str) or not new_password or len(new_password) > 256:
                    raise serializers.ValidationError({'new_password': 'رمز جدید معتبر وارد کنید.'})
                if user.check_password(new_password):
                    raise serializers.ValidationError({'new_password': 'رمز جدید باید با رمز فعلی متفاوت باشد.'})
                try:
                    validate_password(new_password, user)
                except DjangoValidationError as exc:
                    raise serializers.ValidationError({'new_password': exc.messages}) from exc
                user.set_password(new_password)
                user.credential_version += 1
                user.save(update_fields=['password','credential_version'])
                for token in OutstandingToken.objects.filter(user=user):
                    BlacklistedToken.objects.get_or_create(token=token)
                GymStaffAccess.objects.filter(user=user, role='owner', is_active=True).update(onboarding_password_set_at=timezone.now())
                access.refresh_from_db()
                fresh = SessionRefreshToken.for_user(user)
                tokens = {'access': str(fresh.access_token), 'refresh': str(fresh)}
            elif action == 'profile':
                from .serializers import GymPanelUpdateSerializer, FieldEditRequestSerializer
                raw = request.data.get('profile')
                if not isinstance(raw, dict):
                    raise serializers.ValidationError({'profile': 'اطلاعات پروفایل لازم است.'})
                serializer = GymPanelUpdateSerializer(gym, data=raw, partial=True)
                extras = set(raw) - set(serializer.fields)
                if extras:
                    raise serializers.ValidationError({k:'برای اصلاح این فیلد درخواست بررسی ثبت کنید.' for k in extras})
                serializer.is_valid(raise_exception=True)
                data = serializer.validated_data
                if not (data.get('phone', gym.phone) or '').strip() or not (data.get('description', gym.description) or '').strip():
                    raise serializers.ValidationError({'profile': 'تلفن و توضیحات باشگاه را تکمیل کنید.'})
                correction = request.data.get('correction')
                if correction is not None:
                    correction_serializer = FieldEditRequestSerializer(data=correction)
                    correction_serializer.is_valid(raise_exception=True)
                    GymChangeRequest.objects.create(gym=gym,requested_by=user,request_type='field_edit',payload=correction_serializer.validated_data)
                serializer.save()
                access.profile_completed_at=timezone.now()
                access.save(update_fields=['profile_completed_at'])
            elif action == 'units':
                ser = UnitsActionSerializer(data={'units':request.data.get('units',[])})
                ser.is_valid(raise_exception=True)
                allowed_sports=set(gym.sports.values_list('id',flat=True))
                existing = list(gym.sport_units.select_for_update())
                known = {(u.sport_id,u.gender) for u in existing}
                candidates=[]
                for data in ser.validated_data['units']:
                    pair=(data['sport_id'],data['gender'])
                    if pair in known:
                        raise serializers.ValidationError({'units':'این رشته و گروه قبلاً ثبت شده است.'})
                    if pair[0] not in allowed_sports or not gym.accepts_schedule_gender(pair[1]):
                        raise serializers.ValidationError({'units':'رشته یا گروه انتخابی در مجموعه ثبت نشده است.'})
                    if not data['work_days']:
                        raise serializers.ValidationError({'units':'روزهای کاری لازم است.'})
                    unit=GymSportUnit(gym=gym,is_active=False,owner_setup_pending=True,**data)
                    try:unit.full_clean()
                    except DjangoValidationError as exc:raise serializers.ValidationError(exc.message_dict) from exc
                    candidates.append(unit); known.add(pair)
                usable=[u for u in existing if u.is_active or u.owner_setup_pending]+candidates
                if set(gym.schedule_genders()) - {u.gender for u in usable}:
                    raise serializers.ValidationError({'units':'برای هر گروه پذیرش دست‌کم یک واحد تعریف کنید.'})
                for unit in candidates:
                    unit.save()
                    AuditLog.objects.create(gym=gym,user=user,action='sport_unit.setup_draft',object_type='GymSportUnit',object_id=str(unit.pk),metadata={'source':'owner_onboarding'})
                access.units_completed_at=timezone.now()
                access.save(update_fields=['units_completed_at'])
            elif action == 'employees':
                ser=EmployeesActionSerializer(data=request.data)
                ser.is_valid(raise_exception=True)
                staff=GymStaffAccess.objects.filter(gym=gym,is_active=True).exclude(role='owner')
                if ser.validated_data['skip'] and staff.exists():
                    raise serializers.ValidationError({'skip':'پرسنل موجود را تأیید کنید؛ گزینه بدون پرسنل فقط برای باشگاه بدون کارمند است.'})
                if not ser.validated_data['skip'] and not staff.exists():
                    raise serializers.ValidationError({'skip':'کارمندی ثبت نشده است. در صورت نداشتن پرسنل، گزینه بدون پرسنل را انتخاب کنید.'})
                # Do not silently rewrite any existing staff grants. New grants must be scoped.
                for employee in staff.filter(created_at__gte=access.units_completed_at):
                    if not employee.sport_units.filter(gym=gym).filter(Q(is_active=True)|Q(owner_setup_pending=True)).exists():
                        raise serializers.ValidationError({'employees':'برای همه کارکنان جدید حداقل یک واحد مجاز انتخاب کنید.'})
                access.employees_completed_at=timezone.now()
                access.save(update_fields=['employees_completed_at'])
            else:
                return Response({'detail': 'ابتدا قوانین باشگاه را در پنل مدیریت تنظیم کنید.'}, status=409)
        return self._response(access, terms, tokens=tokens)
