from rest_framework import serializers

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
        read_only_fields = ["gym", "added_by", "created_at", "updated_at", "last_visit_at"]

    def validate(self, attrs):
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
            "is_active", "start_date", "end_date", "employee_number", "permission_codes", "created_at",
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

        account = {k: validated_data.pop(k, None) for k in ("password", "phone_number", "username", "full_name", "gender")}
        with transaction.atomic():
            if not validated_data.get("user"):
                validated_data["user"] = User.objects.create_user(
                    phone_number=account["phone_number"], username=account["username"],
                    password=account["password"], full_name=account["full_name"] or "",
                    gender=account["gender"] or "male", is_staff_user=True,
                )
            return super().create(validated_data)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["username"] = instance.user.username  # سازگاری با کلاینت‌های قبلی (read)
        return data

    def get_permission_codes(self, obj):
        return list(obj.permissions.values_list("code", flat=True))


class StaffPermissionAssignSerializer(serializers.Serializer):
    codes = serializers.ListField(child=serializers.CharField(), allow_empty=True)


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
    class Meta:
        model = FinanceTransaction
        fields = [
            "id", "gym", "type", "category", "amount", "date", "description",
            "payment_method", "reference_number", "customer", "employee",
            "course", "created_by", "status", "created_at",
        ]
        read_only_fields = ["gym", "created_by", "created_at"]

    def validate(self, attrs):
        self._ensure_same_gym(attrs.get("customer"), "customer")
        self._ensure_same_gym(attrs.get("course"), "course")
        employee = attrs.get("employee")
        gym_id = self._ctx_gym_id()
        if employee is not None and gym_id is not None:
            from .models import GymStaffAccess
            if not GymStaffAccess.objects.filter(user=employee, gym_id=gym_id).exists():
                raise serializers.ValidationError(
                    {"employee": "این کاربر از کارکنان این باشگاه نیست."}
                )
        return attrs


class CustomerPaymentSerializer(GymScopedValidationMixin, serializers.ModelSerializer):
    remaining_balance = serializers.IntegerField(read_only=True)

    class Meta:
        model = CustomerPayment
        fields = [
            "id", "gym", "customer", "total_price", "amount_paid", "discount",
            "remaining_balance", "description", "payment_method",
            "reference_number", "related_course", "related_transaction",
            "created_by", "created_at",
        ]
        read_only_fields = ["gym", "created_by", "created_at"]

    def validate(self, attrs):
        total = attrs.get("total_price", getattr(self.instance, "total_price", 0))
        paid = attrs.get("amount_paid", getattr(self.instance, "amount_paid", 0))
        discount = attrs.get("discount", getattr(self.instance, "discount", 0))
        if paid < 0 or discount < 0 or total < 0:
            raise serializers.ValidationError("مبالغ نمی‌توانند منفی باشند.")
        if paid > max(0, total - discount):
            raise serializers.ValidationError(
                "مبلغ پرداختی نمی‌تواند از مبلغ قابل پرداخت بیشتر باشد."
            )
        self._ensure_same_gym(attrs.get("customer"), "customer")
        self._ensure_same_gym(attrs.get("related_course"), "related_course")
        self._ensure_same_gym(attrs.get("related_transaction"), "related_transaction")
        return attrs


class RefundSerializer(GymScopedValidationMixin, serializers.ModelSerializer):
    class Meta:
        model = Refund
        fields = [
            "id", "gym", "original_transaction", "amount", "reason",
            "status", "operator", "created_at", "completed_at",
        ]
        read_only_fields = ["gym", "operator", "created_at", "completed_at", "status"]

    def validate(self, attrs):
        tx = attrs.get("original_transaction")
        amount = attrs.get("amount")
        if tx and amount is not None:
            if amount > tx.amount:
                raise serializers.ValidationError(
                    "مبلغ استرداد نمی‌تواند از مبلغ تراکنش بیشتر باشد."
                )
            if tx.type != "income":
                raise serializers.ValidationError("فقط تراکنش درآمد قابل استرداد است.")
        return attrs


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = [
            "id", "gym", "user", "action", "object_type", "object_id",
            "metadata", "created_at",
        ]
        read_only_fields = fields
