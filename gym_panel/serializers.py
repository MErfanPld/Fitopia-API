from rest_framework import serializers
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction

from .models import *
from gym.models import Gym, GymCoach, GymPrice, Sport
from users.models import User


class GymCoachSerializer(serializers.ModelSerializer):
    """
    ساخت/ویرایش مربی توسط باشگاه‌دار.
    با ارسال username + password + phone_number حساب لاگین پنل مربی ساخته می‌شود.
    """
    username = serializers.CharField(required=False, allow_blank=True, write_only=True)
    password = serializers.CharField(
        required=False, write_only=True, min_length=6, style={"input_type": "password"}
    )
    phone_number = serializers.CharField(required=False, allow_blank=True, write_only=True)
    gender = serializers.ChoiceField(
        choices=User.GENDER_CHOICES, required=False, write_only=True,
        help_text="جنسیت حساب ورود مربی (پیش‌فرض male)",
    )

    user_id = serializers.IntegerField(source="user.id", read_only=True, allow_null=True)
    login_username = serializers.CharField(source="user.username", read_only=True, allow_null=True)
    login_phone = serializers.CharField(source="user.phone_number", read_only=True, allow_null=True)
    has_login = serializers.SerializerMethodField()
    public_handle = serializers.CharField(required=False, allow_blank=True, max_length=40,
                                          help_text="نام کاربری عمومی که شاگردان با آن مربی را در اپ پیدا می‌کنند")

    class Meta:
        model = GymCoach
        fields = [
            "id",
            "full_name",
            "image",
            "specialty",
            "bio",
            "sports",
            "is_active",
            "user_id",
            "login_username",
            "login_phone",
            "has_login",
            "public_handle",
            "username",
            "password",
            "phone_number",
            "gender",
        ]
        extra_kwargs = {
            "specialty": {"required": False, "allow_blank": True},
            "bio": {"required": False, "allow_blank": True},
        }

    def get_has_login(self, obj):
        return bool(obj.user_id)

    def to_representation(self, obj):
        data = super().to_representation(obj)
        prof = getattr(obj.user, "coach_public_profile", None) if obj.user_id else None
        data["public_handle"] = prof.handle if prof else ""
        request = self.context.get("request")
        if request and obj.gym_id:
            from .permissions import user_has_perm
            if not (user_has_perm(request.user, obj.gym_id, "employee.view") or
                    user_has_perm(request.user, obj.gym_id, "employee.manage")):
                for key in ("user_id", "login_username", "login_phone"):
                    data.pop(key, None)
        return data

    def validate_public_handle(self, value):
        if not value:
            return ""
        from coach_panel.business import handle_available, normalize_handle
        h = normalize_handle(value)
        owner = self.instance.user if self.instance and self.instance.user_id else None
        if not handle_available(h, owner):
            raise serializers.ValidationError("این نام کاربری عمومی قبلاً گرفته شده است.")
        return h

    def _save_handle(self, coach, handle):
        if not handle:
            return
        if not coach.user_id:
            raise serializers.ValidationError({"public_handle": "برای نام کاربری عمومی، ابتدا حساب ورود مربی را بسازید."})
        from coach_panel.models import CoachProfile
        prof, _ = CoachProfile.objects.get_or_create(user=coach.user, defaults={"handle": handle, "display_name": coach.full_name})
        if prof.handle != handle:
            prof.handle = handle
            prof.save(update_fields=["handle"])

    def validate(self, attrs):
        username = (attrs.get("username") or "").strip()
        password = attrs.get("password")
        phone = (attrs.get("phone_number") or "").strip()
        creating = self.instance is None

        wants_account = bool(username or phone or password)
        if wants_account:
            if not username:
                raise serializers.ValidationError({"username": "برای ساخت حساب، نام کاربری الزامی است."})
            if creating and not password:
                raise serializers.ValidationError({"password": "برای ساخت حساب، رمز عبور الزامی است."})
            if not phone:
                raise serializers.ValidationError({"phone_number": "برای ساخت حساب، شماره موبایل الزامی است."})

            qs_user = User.objects.filter(username=username)
            if self.instance and self.instance.user_id:
                qs_user = qs_user.exclude(pk=self.instance.user_id)
            if qs_user.exists():
                raise serializers.ValidationError({"username": "این نام کاربری قبلاً ثبت شده است."})

            qs_phone = User.objects.filter(phone_number=phone)
            if self.instance and self.instance.user_id:
                qs_phone = qs_phone.exclude(pk=self.instance.user_id)
            if qs_phone.exists():
                raise serializers.ValidationError({"phone_number": "این شماره موبایل قبلاً ثبت شده است."})

        if password:
            try:
                validate_password(password)
            except DjangoValidationError as e:
                raise serializers.ValidationError({"password": list(e.messages)})

        # جلوگیری از تصاحب حساب: مالک یک باشگاه نباید اعتبارنامهٔ کاربری را عوض کند
        # که در باشگاه دیگری نقش دارد یا ادمین پلتفرم است.
        if self.instance is not None and self.instance.user_id and wants_account:
            target = self.instance.user
            elsewhere = GymStaffAccess.objects.filter(user=target).exclude(
                gym_id=self.instance.gym_id
            ).exists()
            elevated = GymStaffAccess.objects.filter(user=target, gym_id=self.instance.gym_id).exclude(role="coach").exists()
            if target.is_staff or target.is_superuser or elsewhere or elevated:
                raise serializers.ValidationError(
                    "این حساب در جای دیگری نیز استفاده می‌شود؛ تغییر اطلاعات ورود مجاز نیست."
                )

        attrs["username"] = username or None
        attrs["phone_number"] = phone or None
        return attrs

    def _ensure_staff_access(self, user, gym):
        access, created = GymStaffAccess.objects.get_or_create(
            user=user,
            gym=gym,
            defaults={"role": "coach", "is_active": True},
        )
        if not created:
            if access.role != "coach":
                # مالک/مدیر را عوض نکن؛ فقط اگر نقش عمومی staff بود به coach ببر
                if access.role in ("staff", "receptionist", ""):
                    access.role = "coach"
            access.is_active = True
            access.save(update_fields=["role", "is_active"])
        return access

    def _create_or_update_user(self, validated_data, gym, existing_user=None):
        username = validated_data.pop("username", None)
        password = validated_data.pop("password", None)
        phone_number = validated_data.pop("phone_number", None)
        gender = validated_data.pop("gender", None) or User.GENDER_MALE

        if not username and not phone_number and not password:
            return existing_user

        if existing_user:
            user = existing_user
            if username:
                user.username = username
            if phone_number:
                user.phone_number = phone_number
            if password:
                user.set_password(password)
            user.is_staff_user = True
            user.is_active = True
            if validated_data.get("full_name") and not user.full_name:
                user.full_name = validated_data["full_name"]
            user.save()
        else:
            if not (username and password and phone_number):
                return None
            user = User.objects.create_user(
                username=username,
                phone_number=phone_number,
                password=password,
                full_name=validated_data.get("full_name") or username,
                gender=gender,
                is_staff_user=True,
                is_active=True,
            )
        self._ensure_staff_access(user, gym)
        return user

    @transaction.atomic
    def create(self, validated_data):
        sports = validated_data.pop("sports", [])
        gym = validated_data.pop("gym")
        handle = validated_data.pop("public_handle", "")
        user = self._create_or_update_user(validated_data, gym, existing_user=None)
        coach = GymCoach.objects.create(gym=gym, user=user, **validated_data)
        if sports:
            coach.sports.set(sports)
        self._save_handle(coach, handle)
        return coach

    @transaction.atomic
    def update(self, instance, validated_data):
        sports = validated_data.pop("sports", None)
        handle = validated_data.pop("public_handle", "")
        gym = instance.gym
        user = self._create_or_update_user(
            validated_data, gym, existing_user=instance.user
        )
        if user is not None:
            instance.user = user
        for attr, val in validated_data.items():
            setattr(instance, attr, val)
        instance.save()
        if sports is not None:
            instance.sports.set(sports)
        self._save_handle(instance, handle)
        return instance


class GymPanelLoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField()


class GymStaffAccessSerializer(serializers.ModelSerializer):
    gym_name = serializers.CharField(source="gym.name", read_only=True)
    permissions = serializers.SerializerMethodField()
    effective_permissions = serializers.SerializerMethodField()
    use_role_defaults = serializers.SerializerMethodField()
    unit_scoped = serializers.SerializerMethodField()
    sport_unit_ids = serializers.SerializerMethodField()
    sport_units_enabled = serializers.BooleanField(source="gym.sport_units_enabled", read_only=True)

    class Meta:
        model = GymStaffAccess
        fields = ["id", "gym", "gym_name", "role", "permissions",
                  "effective_permissions", "use_role_defaults", "unit_scoped", "sport_unit_ids", "sport_units_enabled"]

    def get_permissions(self, obj):
        return sorted(p.code for p in obj.permissions.all())

    def get_effective_permissions(self, obj):
        from .permissions import effective_permission_codes
        return sorted(effective_permission_codes(obj))

    def get_use_role_defaults(self, obj):
        from .permissions import inherits_role_defaults
        return inherits_role_defaults(obj)


    def get_unit_scoped(self, obj):
        from .permissions import access_is_unit_scoped
        return access_is_unit_scoped(obj)

    def get_sport_unit_ids(self, obj):
        return sorted(obj.sport_units.filter(is_active=True).values_list("id", flat=True))


class GymPanelUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Gym
        fields = [
            "description", "phone", "whatsapp", "telegram",
            "instagram", "website", "cover_image", "rules", "working_hours",
        ]
        extra_kwargs = {f: {"required": False} for f in fields}


class FieldEditRequestSerializer(serializers.Serializer):
    name = serializers.CharField(required=False)
    address = serializers.CharField(required=False)
    latitude = serializers.FloatField(required=False)
    longitude = serializers.FloatField(required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("حداقل یک فیلد باید ارسال شود.")
        allowed = {"name", "address", "latitude", "longitude"}
        if not set(attrs.keys()) <= allowed:
            raise serializers.ValidationError("فیلد غیرمجاز ارسال شده.")
        return attrs


class SuggestNewSportSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    category_id = serializers.IntegerField()

    def validate_category_id(self, value):
        from gym.models import SportCategory
        if not SportCategory.objects.filter(id=value).exists():
            raise serializers.ValidationError("دسته‌بندی یافت نشد.")
        return value


from .models import GymChangeRequest, GymTicketMessage


class GymTicketMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = GymTicketMessage
        fields = ["id", "sender_role", "message", "created_at"]
        read_only_fields = ["id", "sender_role", "created_at"]


class GymTicketMessageCreateSerializer(serializers.Serializer):
    message = serializers.CharField()


class GymChangeRequestSerializer(serializers.ModelSerializer):
    messages = GymTicketMessageSerializer(many=True, read_only=True)

    class Meta:
        model = GymChangeRequest
        fields = [
            "id", "request_type", "payload", "status",
            "admin_note", "created_at", "reviewed_at", "messages",
        ]


class GymPriceSerializer(serializers.ModelSerializer):
    sport_name = serializers.CharField(source="sport.name", read_only=True)

    class Meta:
        model = GymPrice
        fields = ["id", "sport", "sport_name", "session_price", "monthly_price", "quarterly_price", "yearly_price"]

    def validate_sport(self, value):
        return value


from .models import GymCustomer


class GymCustomerSerializer(serializers.ModelSerializer):
    sport_name = serializers.CharField(source="sport.name", read_only=True)
    is_fitopia_user = serializers.SerializerMethodField()
    added_by_name = serializers.CharField(source="added_by.full_name", read_only=True)

    class Meta:
        model = GymCustomer
        fields = [
            "id", "full_name", "phone", "sport", "sport_name",
            "source", "added_by", "added_by_name",
            "sessions_total", "sessions_remaining", "price_paid",
            "join_date", "is_fitopia_user", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "source", "added_by", "is_fitopia_user",
            "created_at", "updated_at",
        ]

    def get_is_fitopia_user(self, obj):
        return obj.fitopia_user_id is not None
