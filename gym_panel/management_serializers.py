from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field

from core.private_media import PrivateImageField
from django.utils import timezone
from .models import (
    GymOffering, GymOfferingSchedule, Course, CourseEnrollment,
    SingleSessionPurchase, StaffPermission, GymStaffAccess,
    FinanceTransaction, CustomerPayment, Refund, AuditLog,
    GymCustomer, GymVisit,
)


class GymScopedValidationMixin:
    """اطمینان از اینکه FKهای ارسالی متعلق به همان باشگاهِ مسیر (gym_id) هستند."""

    def _ctx_gym_id(self):
        view = self.context.get("view")
        gym_id = getattr(view, "kwargs", {}).get("gym_id") if view else None
        return int(gym_id) if gym_id is not None else None

    def _ensure_same_gym(self, obj, field, gym_attr="gym_id"):
        gym_id = self._ctx_gym_id()
        if obj is not None and gym_id is not None and getattr(obj, gym_attr) != gym_id:
            raise serializers.ValidationError(
                {field: "این مورد متعلق به این باشگاه نیست."}
            )


class GymOfferingScheduleSerializer(serializers.ModelSerializer):
    class Meta:
        model = GymOfferingSchedule
        fields = ["id", "day_of_week", "start_time", "end_time"]

    def validate(self, attrs):
        start = attrs.get("start_time") or getattr(self.instance, "start_time", None)
        end = attrs.get("end_time") or getattr(self.instance, "end_time", None)
        if start and end and end <= start:
            raise serializers.ValidationError("ساعت پایان باید بعد از شروع باشد.")
        return attrs


class GymOfferingSerializer(GymScopedValidationMixin, serializers.ModelSerializer):
    schedules = GymOfferingScheduleSerializer(many=True, required=False)
    sport_name = serializers.CharField(source="sport.name", read_only=True)

    class Meta:
        model = GymOffering
        fields = [
            "id", "gym", "sport", "sport_name", "description", "coaches",
            "capacity", "single_session_price", "course_price", "monthly_price",
            "duration_minutes", "skill_level", "gender_restriction",
            "min_age", "max_age", "is_active", "schedules",
            "created_at", "updated_at",
        ]
        read_only_fields = ["gym", "created_at", "updated_at"]

    def validate(self, attrs):
        for coach in attrs.get("coaches", []) or []:
            self._ensure_same_gym(coach, "coaches")
        return attrs

    def create(self, validated_data):
        schedules = validated_data.pop("schedules", [])
        coaches = validated_data.pop("coaches", [])
        offering = GymOffering.objects.create(**validated_data)
        if coaches:
            offering.coaches.set(coaches)
        for s in schedules:
            GymOfferingSchedule.objects.create(offering=offering, **s)
        return offering

    def update(self, instance, validated_data):
        schedules = validated_data.pop("schedules", None)
        coaches = validated_data.pop("coaches", None)
        for k, v in validated_data.items():
            setattr(instance, k, v)
        instance.save()
        if coaches is not None:
            instance.coaches.set(coaches)
        if schedules is not None:
            instance.schedules.all().delete()
            for s in schedules:
                GymOfferingSchedule.objects.create(offering=instance, **s)
        return instance


class CourseSerializer(GymScopedValidationMixin, serializers.ModelSerializer):
    enrollment_count = serializers.IntegerField(read_only=True)
    remaining_capacity = serializers.IntegerField(read_only=True)
    sport_name = serializers.CharField(source="sport.name", read_only=True)

    class Meta:
        model = Course
        fields = [
            "id", "gym", "sport", "sport_name", "offering", "coach", "title",
            "description", "start_date", "end_date", "start_time", "end_time",
            "days_of_week", "capacity", "price", "status", "is_active",
            "enrollment_count", "remaining_capacity", "created_at", "updated_at",
        ]
        read_only_fields = ["gym", "created_at", "updated_at"]

    def validate(self, attrs):
        start = attrs.get("start_date") or getattr(self.instance, "start_date", None)
        end = attrs.get("end_date") or getattr(self.instance, "end_date", None)
        if start and end and end < start:
            raise serializers.ValidationError("تاریخ پایان نمی‌تواند قبل از شروع باشد.")
        self._ensure_same_gym(attrs.get("coach"), "coach")
        self._ensure_same_gym(attrs.get("offering"), "offering")
        return attrs


class CourseEnrollmentSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.full_name", read_only=True)

    class Meta:
        model = CourseEnrollment
        fields = [
            "id", "course", "customer", "customer_name", "status",
            "enrolled_at", "price_paid",
        ]
        read_only_fields = ["enrolled_at"]


class GymCustomerExpandedSerializer(GymScopedValidationMixin, serializers.ModelSerializer):
    sessions_remaining_calc = serializers.SerializerMethodField()
    photo = PrivateImageField(required=False, allow_null=True)

    class Meta:
        model = GymCustomer
        fields = [
            "id", "gym", "fitopia_user", "full_name", "phone", "sport", "coach",
            "source", "added_by", "sessions_total", "sessions_remaining",
            "sessions_used", "price_paid", "join_date", "photo",
            "membership_status", "membership_type", "membership_start",
            "membership_end", "notes", "is_active", "last_visit_at",
            "sessions_remaining_calc", "created_at", "updated_at",
        ]
        read_only_fields = ["gym", "added_by", "created_at", "updated_at", "last_visit_at", "fitopia_user", "source"]

    def validate(self, attrs):
        if self.initial_data.get("fitopia_user") not in (None, "") or self.initial_data.get("source", "manual") != "manual":
            raise serializers.ValidationError("ثبت یا تغییر مشتری فیتوپیا از این مسیر مجاز نیست.")
        self._ensure_same_gym(attrs.get("coach"), "coach")
        return attrs

    def get_sessions_remaining_calc(self, obj):
        if obj.sessions_total is None:
            return obj.sessions_remaining
        return max(0, (obj.sessions_total or 0) - (obj.sessions_used or 0))


class SingleSessionSerializer(GymScopedValidationMixin, serializers.ModelSerializer):
    class Meta:
        model = SingleSessionPurchase
        fields = [
            "id", "gym", "customer", "sport", "price", "status",
            "purchased_at", "used_at", "expires_at", "transaction",
        ]
        read_only_fields = ["gym", "purchased_at", "used_at", "transaction"]

    def validate(self, attrs):
        self._ensure_same_gym(attrs.get("customer"), "customer")
        return attrs


class StaffAccessSerializer(serializers.ModelSerializer):
    """
    کارمند باشگاه. دو حالت ساخت (فقط توسط مجاز به employee.manage):
    1) `user` = شناسهٔ کاربر موجود؛
    2) فیلدهای حساب جدید (`password` + `phone_number` و/یا `username`، اختیاری `full_name`,
       `gender`) ⇒ حساب ساخته می‌شود (بدون OTP؛ مانند ساخت مربی) و همان لحظه به باشگاه وصل می‌شود.
    """

    permission_codes = serializers.SerializerMethodField()
    effective_permissions = serializers.SerializerMethodField()
    use_role_defaults = serializers.SerializerMethodField()
    unit_scoped = serializers.SerializerMethodField()
    permission_team_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    permission_team_name = serializers.CharField(source="permission_team.name", read_only=True, allow_null=True)
    permission_mode = serializers.ChoiceField(choices=["default","custom","team"],required=False,write_only=True)
    custom_permission_codes = serializers.ListField(child=serializers.ChoiceField(choices=[x[0] for x in StaffPermission.CODE_CHOICES]),
        required=False,allow_empty=True,max_length=len(StaffPermission.CODE_CHOICES),write_only=True)
    sport_unit_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, write_only=True, max_length=100)
    user_phone = serializers.CharField(source="user.phone_number", read_only=True)
    username = serializers.CharField(required=False, allow_blank=True, write_only=True)
    login_username = serializers.CharField(source="user.username", read_only=True)
    password = serializers.CharField(required=False, write_only=True, style={"input_type": "password"})
    phone_number = serializers.CharField(required=False, allow_blank=True, write_only=True)
    full_name = serializers.CharField(required=False, allow_blank=True, write_only=True, max_length=255)
    gender = serializers.ChoiceField(choices=[("male", "male"), ("female", "female")], required=False, write_only=True)
    user_full_name = serializers.CharField(source="user.full_name", read_only=True)

    class Meta:
        model = GymStaffAccess
        fields = [
            "id", "user", "username", "login_username", "user_phone", "user_full_name", "gym", "role",
            "is_active", "start_date", "end_date", "employee_number", "permission_codes",
            "effective_permissions", "use_role_defaults", "unit_scoped", "sport_unit_ids", "created_at",
            "permission_team_id","permission_team_name","permission_mode","custom_permission_codes",
            "password", "phone_number", "full_name", "gender",
        ]
        read_only_fields = ["gym", "created_at"]
        extra_kwargs = {"user": {"required": False}}

    def validate_role(self, value):
        valid = {c[0] for c in GymStaffAccess.ROLE_CHOICES}
        if value not in valid:
            raise serializers.ValidationError("نقش نامعتبر است.")
        return value

    def validate(self, attrs):
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError
        from users.models import User

        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end = attrs.get("end_date", getattr(self.instance, "end_date", None))
        if start and end and start > end:
            raise serializers.ValidationError({"end_date": "تاریخ پایان از تاریخ شروع کوچک‌تر است."})
        # New employee role must be explicit or limited to staff; never default to owner.
        if self.instance is None:
            attrs.setdefault("role", "staff")
            if attrs.get("user") and (attrs["user"].is_superuser or attrs["user"].is_staff or not attrs["user"].is_active):
                raise serializers.ValidationError({"user": "حساب مدیریت پلتفرم قابل افزودن نیست."})
        from gym.models import Gym, GymSportUnit
        from .permission_teams import active_team, gym_owner_setup_in_progress
        gym_id=self.context["view"].kwargs["gym_id"]
        gym=Gym.objects.get(pk=gym_id)
        role=attrs.get("role",getattr(self.instance,"role","staff"))
        mode=attrs.get("permission_mode")
        team_id=attrs.get("permission_team_id")
        custom=attrs.get("custom_permission_codes",[])
        if mode is None and ("permission_team_id" in attrs or "custom_permission_codes" in attrs):
            raise serializers.ValidationError({"permission_mode":"روش تخصیص مجوز را انتخاب کنید."})
        if mode:
            if role=="owner" and mode!="default":
                raise serializers.ValidationError({"permission_mode":"مالک همواره تمام مجوزها را دارد."})
            if len(custom)!=len(set(custom)):
                raise serializers.ValidationError({"custom_permission_codes":"مجوز تکراری مجاز نیست."})
            if mode=="team":
                if not team_id or custom:
                    raise serializers.ValidationError({"permission_team_id":"یک گروه فعال بدون مجوز سفارشی انتخاب کنید."})
                self.selected_team=active_team(gym_id,team_id)
            elif team_id or (mode=="default" and custom):
                raise serializers.ValidationError({"permission_mode":"روش تخصیص و مجوزها هم‌خوانی ندارند."})
        from .permissions import get_staff_access
        actor_access=get_staff_access(self.context["request"].user,gym_id)
        actor_is_owner=bool(actor_access and actor_access.role=="owner")
        onboarding=gym_owner_setup_in_progress(gym)
        # A draft owner-created unit can be assigned only by the owner and
        # only before explicit activation. It never grants access before admin
        # approval; scoped_units filters inactive units at runtime.
        rows=list(GymSportUnit.objects.filter(gym_id=gym_id))
        pending=any(getattr(row,"owner_setup_pending",False) for row in rows)
        allowed={row.pk for row in rows if row.is_active or (
            not gym.sport_units_enabled and actor_is_owner and getattr(row,"owner_setup_pending",False))}
        explicit_selection="sport_unit_ids" in attrs
        if explicit_selection:
            units=attrs["sport_unit_ids"]
            if len(units)!=len(set(units)):
                raise serializers.ValidationError({"sport_unit_ids":"واحد تکراری مجاز نیست."})
            if not set(units)<=allowed:
                raise serializers.ValidationError({"sport_unit_ids":"واحد فعال یا آماده‌سازی مجاز متعلق به این باشگاه انتخاب کنید."})
            if units and role=="owner":
                raise serializers.ValidationError({"sport_unit_ids":"مالک به همه واحدها دسترسی دارد."})
        else:
            units=list(self.instance.sport_units.values_list("pk",flat=True)) if self.instance else []
        active=attrs.get("is_active",getattr(self.instance,"is_active",True))
        requires_units=gym.sport_units_enabled or bool(getattr(self.instance,"onboarding_unit_scope",False)) or ((pending or onboarding) and (self.instance is None or explicit_selection))
        if role!="owner" and active and requires_units and not (set(units)&allowed):
            raise serializers.ValidationError({"sport_unit_ids":"برای کارمند فعال حداقل یک واحد ورزشی مجاز انتخاب کنید."})
        account_keys = ("password", "phone_number", "username", "full_name", "gender")
        wants_account = any(attrs.get(k) for k in account_keys)
        if self.instance is not None:
            if wants_account:
                raise serializers.ValidationError("ویرایش اطلاعات حساب از این مسیر ممکن نیست.")
            return attrs
        if attrs.get("user") and wants_account:
            raise serializers.ValidationError("یا کاربر موجود را انتخاب کنید یا اطلاعات حساب جدید بدهید، نه هر دو.")
        if not attrs.get("user") and not wants_account:
            raise serializers.ValidationError({"user": "کاربر یا اطلاعات حساب جدید الزامی است."})
        if wants_account:
            from accounts.otp import normalize_phone

            phone = (attrs.get("phone_number") or "").strip()
            uname = (attrs.get("username") or "").strip()
            if not phone and not uname:
                raise serializers.ValidationError("موبایل یا نام کاربری الزامی است.")
            if not attrs.get("password"):
                raise serializers.ValidationError({"password": "رمز عبور الزامی است."})
            if phone:
                phone = normalize_phone(phone)  # ValidationError فیلد phone_number
                if User.objects.filter(phone_number=phone).exists():
                    raise serializers.ValidationError({"phone_number": "این شماره موبایل قبلاً ثبت شده است."})
            if uname and User.objects.filter(username=uname).exists():
                raise serializers.ValidationError({"username": "این نام کاربری قبلاً ثبت شده است."})
            try:
                validate_password(attrs["password"])
            except DjangoValidationError as e:
                raise serializers.ValidationError({"password": list(e.messages)})
            attrs["phone_number"], attrs["username"] = phone or None, uname or None
        return attrs

    def create(self, validated_data):
        from django.db import transaction
        from users.models import User

        from .permission_teams import set_assignment
        unit_ids = validated_data.pop("sport_unit_ids", None)
        mode=validated_data.pop("permission_mode",None)
        validated_data.pop("permission_team_id",None)
        codes=validated_data.pop("custom_permission_codes",[])
        account = {k: validated_data.pop(k, None) for k in ("password", "phone_number", "username", "full_name", "gender")}
        with transaction.atomic():
            if not validated_data.get("user"):
                validated_data["user"] = User.objects.create_user(
                    phone_number=account["phone_number"], username=account["username"],
                    password=account["password"], full_name=account["full_name"] or "",
                    gender=account["gender"] or "male", is_staff_user=True,
                )
            access = super().create(validated_data)
            if unit_ids is not None:
                access.sport_units.set(unit_ids)
            if mode:
                set_assignment(access,mode,codes,getattr(self,"selected_team",None))
            return access

    def update(self, instance, validated_data):
        from .permission_teams import set_assignment
        unit_ids = validated_data.pop("sport_unit_ids", None)
        mode=validated_data.pop("permission_mode",None)
        validated_data.pop("permission_team_id",None)
        codes=validated_data.pop("custom_permission_codes",[])
        instance = super().update(instance, validated_data)
        if instance.role == "owner":
            instance.sport_units.clear()
        elif unit_ids is not None:
            instance.sport_units.set(unit_ids)
        if instance.role=="owner" and instance.permission_team_id:
            set_assignment(instance,"default")
        elif mode:
            set_assignment(instance,mode,codes,getattr(self,"selected_team",None))
        return instance

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["username"] = instance.user.username  # سازگاری با کلاینت‌های قبلی (read)
        data["sport_unit_ids"] = sorted(unit.pk for unit in instance.sport_units.all()
            if unit.gym_id==instance.gym_id and (unit.is_active or (
                not instance.gym.sport_units_enabled and getattr(unit,"owner_setup_pending",False))))
        return data

    def get_permission_codes(self, obj):
        from .permissions import explicit_permission_codes
        return sorted(explicit_permission_codes(obj))

    def get_effective_permissions(self, obj):
        from .permissions import effective_permission_codes
        return sorted(effective_permission_codes(obj))

    def get_use_role_defaults(self, obj):
        from .permissions import inherits_role_defaults
        return inherits_role_defaults(obj)


    def get_unit_scoped(self, obj):
        from .permissions import access_is_unit_scoped
        return access_is_unit_scoped(obj)


class StaffPermissionAssignSerializer(serializers.Serializer):
    codes = serializers.ListField(
        child=serializers.ChoiceField(choices=[x[0] for x in StaffPermission.CODE_CHOICES]),
        allow_empty=True, max_length=len(StaffPermission.CODE_CHOICES), required=False, default=list,
    )
    permission_team_id = serializers.IntegerField(required=False,min_value=1,allow_null=True)
    use_role_defaults = serializers.BooleanField(required=False, default=False)

    def validate(self, attrs):
        if len(attrs["codes"]) != len(set(attrs["codes"])):
            raise serializers.ValidationError({"codes": "مجوز تکراری مجاز نیست."})
        if attrs["use_role_defaults"] and attrs["codes"]:
            raise serializers.ValidationError({"codes": "حالت پیش‌فرض نقش با مجوز سفارشی هم‌زمان مجاز نیست."})
        if attrs.get("permission_team_id") and (attrs["use_role_defaults"] or attrs["codes"]):
            raise serializers.ValidationError({"permission_team_id":"تخصیص گروه با حالت پیش‌فرض یا مجوز سفارشی هم‌زمان مجاز نیست."})
        if "codes" not in self.initial_data and not attrs.get("permission_team_id"):
            raise serializers.ValidationError({"codes":"در حالت انفرادی باید فهرست مجوزها مشخص شود."})
        return attrs


class CheckInSerializer(serializers.Serializer):
    customer_id = serializers.IntegerField()
    method = serializers.ChoiceField(
        choices=["qr", "manual", "membership"], default="manual"
    )
    sport_id = serializers.IntegerField(required=False, allow_null=True)

    def validate_sport_id(self, value):
        from gym.models import Sport
        if value is not None and not Sport.objects.filter(pk=value).exists():
            raise serializers.ValidationError("رشته ورزشی یافت نشد.")
        return value


class CheckOutSerializer(serializers.Serializer):
    visit_id = serializers.IntegerField()


class GymVisitSerializer(serializers.ModelSerializer):
    sport_name = serializers.CharField(source="sport.name", read_only=True, default=None)
    customer_name = serializers.CharField(source="customer.full_name", read_only=True)

    class Meta:
        model = GymVisit
        fields = [
            "id", "gym", "customer", "customer_name", "sport", "sport_name", "price", "source",
            "method", "check_in_at", "check_out_at", "is_open",
            "registered_by", "guest_name", "guest_phone", "created_at",
        ]
        read_only_fields = fields


class FinanceTransactionSerializer(GymScopedValidationMixin, serializers.ModelSerializer):
    refundable_amount = serializers.SerializerMethodField()

    def get_refundable_amount(self, obj) -> int:
        from django.db.models import Sum
        if obj.type != "income" or obj.status != "completed":
            return 0
        refunded = getattr(obj, "completed_refunds", None)
        if refunded is None:
            refunded = obj.refunds.filter(status="completed").aggregate(s=Sum("amount", default=0))["s"]
        return max(0, obj.amount - refunded)

    class Meta:
        model = FinanceTransaction
        fields = [
            "id", "gym", "type", "category", "amount", "date", "description",
            "payment_method", "reference_number", "customer", "employee",
            "course", "created_by", "status", "created_at", "refundable_amount",
        ]
        read_only_fields = ["gym", "created_by", "created_at"]

    def validate(self, attrs):
        self._ensure_same_gym(attrs.get("customer"), "customer")
        if attrs.get("customer") and (attrs["customer"].source != "manual" or attrs["customer"].fitopia_user_id):
            raise serializers.ValidationError({"customer": "حساب مالی مستقیم فقط برای مشتری مستقل باشگاه است."})
        self._ensure_same_gym(attrs.get("course"), "course")
        if attrs.get("amount", 0) <= 0:
            raise serializers.ValidationError({"amount": "مبلغ باید بیشتر از صفر باشد."})
        if attrs.get("status") == "refunded":
            raise serializers.ValidationError({"status": "استرداد فقط از مسیر مالی استرداد مجاز است."})
        if attrs.get("date") and attrs["date"] > timezone.localdate():
            raise serializers.ValidationError({"date": "تاریخ ثبت مالی در آینده مجاز نیست."})
        if (attrs.get("category") in ("membership", "course", "single_session", "other_income")) != (attrs.get("type") == "income"):
            raise serializers.ValidationError({"category": "نوع تراکنش و دسته مالی منطبق نیستند."})
        employee = attrs.get("employee")
        gym_id = self._ctx_gym_id()
        if employee is not None and gym_id is not None:
            from .models import GymStaffAccess
            if not GymStaffAccess.objects.filter(user=employee, gym_id=gym_id).exists():
                raise serializers.ValidationError(
                    {"employee": "این کاربر از کارکنان این باشگاه نیست."}
                )
        return attrs


class CustomerInstallmentRowSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    amount = serializers.IntegerField()
    payment_method = serializers.ChoiceField(choices=FinanceTransaction.PAYMENT_METHOD_CHOICES)
    reference_number = serializers.CharField(allow_blank=True)
    date = serializers.DateField()


class CustomerPaymentSerializer(GymScopedValidationMixin, serializers.ModelSerializer):
    remaining_balance = serializers.IntegerField(read_only=True)
    net_paid = serializers.IntegerField(read_only=True)
    refund_amount = serializers.IntegerField(read_only=True)
    installments = serializers.SerializerMethodField()
    idempotency_key = serializers.UUIDField(required=False, allow_null=True, write_only=True)

    @extend_schema_field(CustomerInstallmentRowSerializer(many=True))
    def get_installments(self, obj):
        return [{"id": row.pk, "amount": row.transaction.amount,
                 "payment_method": row.transaction.payment_method,
                 "reference_number": row.transaction.reference_number,
                 "date": row.transaction.date}
                for row in obj.installments.all()]

    class Meta:
        model = CustomerPayment
        fields = [
            "id", "gym", "customer", "total_price", "amount_paid", "discount",
            "remaining_balance", "net_paid", "refund_amount", "installments",
            "description", "payment_method", "reference_number", "related_course", "related_transaction",
            "created_by", "created_at", "idempotency_key",
        ]
        read_only_fields = ["gym", "created_by", "created_at"]

    def validate(self, attrs):
        total = attrs.get("total_price", getattr(self.instance, "total_price", 0))
        paid = attrs.get("amount_paid", getattr(self.instance, "amount_paid", 0))
        discount = attrs.get("discount", getattr(self.instance, "discount", 0))
        if paid < 0 or discount < 0 or total < 0:
            raise serializers.ValidationError("مبالغ نمی‌توانند منفی باشند.")
        if discount > total:
            raise serializers.ValidationError({"discount": "تخفیف نمی‌تواند از قیمت بیشتر باشد."})
        if "related_transaction" in attrs and attrs["related_transaction"] is not None:
            raise serializers.ValidationError({"related_transaction": "تراکنش پرداخت توسط سرور ثبت می‌شود."})
        if paid > max(0, total - discount):
            raise serializers.ValidationError(
                "مبلغ پرداختی نمی‌تواند از مبلغ قابل پرداخت بیشتر باشد."
            )
        self._ensure_same_gym(attrs.get("customer"), "customer")
        if attrs.get("customer") and (attrs["customer"].source != "manual" or attrs["customer"].fitopia_user_id):
            raise serializers.ValidationError({"customer": "پرداخت مستقیم فقط برای مشتری مستقل باشگاه است."})
        self._ensure_same_gym(attrs.get("related_course"), "related_course")
        self._ensure_same_gym(attrs.get("related_transaction"), "related_transaction")
        return attrs


class RefundSerializer(GymScopedValidationMixin, serializers.ModelSerializer):
    idempotency_key = serializers.UUIDField(required=False, allow_null=True, write_only=True)

    class Meta:
        model = Refund
        fields = [
            "id", "gym", "original_transaction", "amount", "reason",
            "status", "operator", "created_at", "completed_at", "idempotency_key",
        ]
        read_only_fields = ["gym", "operator", "created_at", "completed_at", "status"]

    def validate(self, attrs):
        tx = attrs.get("original_transaction")
        amount = attrs.get("amount")
        if tx and amount is not None:
            self._ensure_same_gym(tx, "original_transaction")
            if amount <= 0:
                raise serializers.ValidationError("مبلغ استرداد باید مثبت باشد.")
            if amount > tx.amount:
                raise serializers.ValidationError(
                    "مبلغ استرداد نمی‌تواند از مبلغ تراکنش بیشتر باشد."
                )
            if tx.type != "income":
                raise serializers.ValidationError("فقط تراکنش درآمد قابل استرداد است.")
        return attrs


class CustomerInstallmentSerializer(serializers.Serializer):
    amount = serializers.IntegerField(min_value=1, max_value=2147483647)
    payment_method = serializers.ChoiceField(choices=FinanceTransaction.PAYMENT_METHOD_CHOICES)
    reference_number = serializers.CharField(max_length=100, allow_blank=True, required=False, default="")
    idempotency_key = serializers.UUIDField()

    def validate(self, attrs):
        if attrs["payment_method"] != "cash" and not attrs["reference_number"]:
            raise serializers.ValidationError({"reference_number": "کد پیگیری پرداخت غیرنقدی الزامی است."})
        return attrs


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = [
            "id", "gym", "user", "action", "object_type", "object_id",
            "metadata", "created_at",
        ]
        read_only_fields = fields
