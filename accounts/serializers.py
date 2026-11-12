from rest_framework import serializers
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError

from users.models import User

from core.private_media import PrivateImageField
from .models import PhoneOTP
from .otp import normalize_phone

MAX_AVATAR_BYTES = 2 * 1024 * 1024


class RegisterSerializer(serializers.ModelSerializer):
    """ثبت‌نام با شماره موبایل + کد پیامکی ۵رقمی. رمز عبور اختیاری است."""

    phone_number = serializers.CharField(max_length=15)
    full_name = serializers.CharField(
        max_length=255, trim_whitespace=True, allow_blank=False, required=True,
        error_messages={
            "required": "نام و نام خانوادگی الزامی است.",
            "blank": "نام و نام خانوادگی نمی‌تواند خالی باشد.",
            "null": "نام و نام خانوادگی الزامی است.",
            "invalid": "نام و نام خانوادگی باید متن باشد.",
            "max_length": "نام و نام خانوادگی حداکثر ۲۵۵ نویسه است.",
        },
    )
    otp_code = serializers.CharField(write_only=True, help_text="کد ۵رقمی پیامک")
    password = serializers.CharField(
        write_only=True, required=False, allow_blank=True, min_length=8
    )
    gender = serializers.ChoiceField(
        choices=User.GENDER_CHOICES,
        required=True,
        help_text="male | female",
    )
    birth_date = serializers.DateField(
        required=True,
        help_text="YYYY-MM-DD (میلادی)",
        error_messages={
            "required": "تاریخ تولد الزامی است.",
            "null": "تاریخ تولد الزامی است.",
            "invalid": "تاریخ تولد نامعتبر است (قالب YYYY-MM-DD).",
        },
    )

    class Meta:
        model = User
        fields = [
            "phone_number",
            "otp_code",
            "username",
            "full_name",
            "gender",
            "birth_date",
            "password",
        ]

    def validate_birth_date(self, value):
        from django.utils import timezone

        if value > timezone.localdate():
            raise serializers.ValidationError("تاریخ تولد نمی‌تواند در آینده باشد.")
        if value.year < 1900:
            raise serializers.ValidationError("تاریخ تولد نامعتبر است.")
        return value

    def validate_phone_number(self, value):
        phone = normalize_phone(value)
        if User.objects.filter(phone_number=phone).exists():
            raise serializers.ValidationError("این شماره موبایل قبلاً ثبت شده است.")
        return phone

    def validate_full_name(self, value):
        value = " ".join(str(value).split())  # فاصله‌های اضافی/خط جدید یکدست
        if not value:
            raise serializers.ValidationError("نام و نام خانوادگی نمی‌تواند خالی باشد.")
        return value

    def validate_username(self, value):
        if value and User.objects.filter(username=value).exists():
            raise serializers.ValidationError("این نام کاربری قبلاً ثبت شده است.")
        return value or None

    def validate(self, attrs):
        password = attrs.get("password")
        if password:
            try:
                validate_password(password)
            except DjangoValidationError as e:
                raise serializers.ValidationError({"password": list(e.messages)})
        return attrs

    def create(self, validated_data):
        validated_data.pop("otp_code", None)
        return User.objects.create_user(
            phone_number=validated_data["phone_number"],
            username=validated_data.get("username"),
            full_name=validated_data["full_name"],
            gender=validated_data["gender"],
            birth_date=validated_data["birth_date"],
            password=validated_data.get("password") or None,
        )


class SendOTPSerializer(serializers.Serializer):
    phone_number = serializers.CharField(max_length=20)
    purpose = serializers.ChoiceField(
        choices=[PhoneOTP.PURPOSE_REGISTER, PhoneOTP.PURPOSE_LOGIN, PhoneOTP.PURPOSE_RESET],
        required=False,
    )

    def validate_phone_number(self, value):
        return normalize_phone(value)


class OTPLoginSerializer(serializers.Serializer):
    phone_number = serializers.CharField(max_length=20)
    otp_code = serializers.CharField()
    remember_me = serializers.BooleanField(required=False, default=False)

    def validate_phone_number(self, value):
        return normalize_phone(value)


class PasswordResetSerializer(serializers.Serializer):
    phone_number = serializers.CharField(max_length=20)
    otp_code = serializers.CharField()
    new_password = serializers.CharField(min_length=8)
    confirm_password = serializers.CharField()

    def validate_phone_number(self, value):
        return normalize_phone(value)

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": "رمز جدید و تکرار آن یکسان نیستند."}
            )
        return attrs


class LoginSerializer(serializers.Serializer):
    """شماره موبایل یا نام کاربری + رمز؛ اختیاری: مرا به خاطر بسپار (۱۰ روز)."""

    username = serializers.CharField(help_text="شماره موبایل یا نام کاربری")
    password = serializers.CharField()
    remember_me = serializers.BooleanField(
        required=False,
        default=False,
        help_text="اگر true باشد، نشست تا ۱۰ روز معتبر می‌ماند",
    )


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class UserProfileSerializer(serializers.ModelSerializer):
    avatar = PrivateImageField(read_only=True)
    profile_complete = serializers.SerializerMethodField()

    def get_profile_complete(self, obj):
        return bool((obj.full_name or "").strip() and obj.gender and obj.birth_date)

    class Meta:
        model = User
        fields = (
            "id",
            "phone_number",
            "username",
            "full_name",
            "gender",
            "birth_date",
            "avatar",
            "profile_complete",
            "is_staff_user",
            "created_at",
        )
        read_only_fields = (
            "id",
            "phone_number",
            "is_staff_user",
            "created_at",
        )


class UserProfileUpdateSerializer(serializers.ModelSerializer):
    gender = serializers.ChoiceField(
        choices=User.GENDER_CHOICES,
        required=True,
        help_text="male | female",
    )

    class Meta:
        model = User
        fields = (
            "username",
            "full_name",
            "gender",
            "birth_date",
            "avatar",
        )

    def validate_full_name(self, value):
        # برای کاربران قدیمی بدون نام، PATCH بدون این فیلد مجاز می‌ماند؛ ولی ارسال مقدار خالی مجاز نیست
        value = " ".join(str(value).split())
        if not value:
            raise serializers.ValidationError("نام و نام خانوادگی نمی‌تواند خالی باشد.")
        return value

    def validate_avatar(self, value):
        if value and getattr(value, "size", 0) > MAX_AVATAR_BYTES:
            raise serializers.ValidationError("حجم تصویر نباید بیش از ۲ مگابایت باشد.")
        return value

    def validate_username(self, value):
        if value:
            qs = User.objects.filter(username=value)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError("این نام کاربری قبلاً ثبت شده است.")
        return value


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField()
    new_password = serializers.CharField(min_length=8)
    confirm_password = serializers.CharField()

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": "رمز جدید و تکرار آن یکسان نیستند."}
            )
        try:
            validate_password(attrs["new_password"])
        except DjangoValidationError as e:
            raise serializers.ValidationError({"new_password": list(e.messages)})
        return attrs


class SupportTicketSerializer(serializers.ModelSerializer):
    subject = serializers.CharField(max_length=120, trim_whitespace=True, error_messages={"blank": "موضوع را بنویسید.", "required": "موضوع را بنویسید."})
    message = serializers.CharField(max_length=2000, min_length=5, trim_whitespace=True, error_messages={
        "blank": "متن پیام را بنویسید.", "required": "متن پیام را بنویسید.", "min_length": "متن پیام خیلی کوتاه است.", "max_length": "متن پیام حداکثر ۲۰۰۰ نویسه است."})

    class Meta:
        from .models import SupportTicket as _M
        model = _M
        fields = ("id", "subject", "message", "status", "admin_reply", "created_at", "replied_at")
        read_only_fields = ("id", "status", "admin_reply", "created_at", "replied_at")
