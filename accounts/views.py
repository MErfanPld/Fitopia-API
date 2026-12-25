from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Q

from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.throttling import ScopedRateThrottle

from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings as jwt_settings

from drf_spectacular.utils import extend_schema

from .models import PhoneOTP
from .authentication import SessionRefreshToken, SessionTokenRefreshSerializer
from .otp import issue_otp, verify_otp, OTP_LENGTH
from .serializers import (
    SendOTPSerializer,
    OTPLoginSerializer,
    PasswordResetSerializer,
    LogoutSerializer,
    RegisterSerializer,
    LoginSerializer,
    UserProfileSerializer,
    UserProfileUpdateSerializer,
    ChangePasswordSerializer,
)

from users.serializers import UserSerializer

User = get_user_model()

REMEMBER_ME_DAYS = 10


def get_tokens(user, remember_me=False):
    """
    صدور JWT.
    طول عمر از تنظیمات SIMPLE_JWT (پیش‌فرض: access ۱۰ دقیقه، refresh ۳۶ ساعت).
    """
    refresh = SessionRefreshToken.for_user(user)
    access = refresh.access_token

    # طول عمر همیشه از SIMPLE_JWT (access کوتاه + refresh)؛ remember_me دیگر توکن بلندمدت صادر نمی‌کند
    access_lifetime = jwt_settings.ACCESS_TOKEN_LIFETIME
    refresh_lifetime = jwt_settings.REFRESH_TOKEN_LIFETIME
    access_days = int(access_lifetime.total_seconds() // 86400) or 1
    refresh_days = int(refresh_lifetime.total_seconds() // 86400) or 1

    return {
        "refresh": str(refresh),
        "access": str(access),
        "remember_me": bool(remember_me),
        "access_lifetime_days": access_days,
        "refresh_lifetime_days": refresh_days,
        "access_expires_in": int(access_lifetime.total_seconds()),
        "refresh_expires_in": int(refresh_lifetime.total_seconds()),
    }


def resolve_user_by_identifier(identifier):
    """Resolve user by phone_number or username."""
    return User.objects.filter(
        Q(phone_number=identifier) | Q(username=identifier)
    ).first()


class RegisterView(generics.CreateAPIView):
    authentication_classes = []
    queryset = User.objects.all()
    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_register"

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        verify_otp(
            serializer.validated_data["phone_number"],
            PhoneOTP.PURPOSE_REGISTER,
            serializer.validated_data["otp_code"],
        )
        user = serializer.save()
        return Response(
            {
                "tokens": get_tokens(user),
                "user": UserSerializer(user).data,
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(GenericAPIView):
    authentication_classes = []
    serializer_class = LoginSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_login"

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        identifier = serializer.validated_data["username"]
        password = serializer.validated_data["password"]
        remember_me = serializer.validated_data.get("remember_me", False)

        user = resolve_user_by_identifier(identifier)
        if not user or not user.check_password(password):
            return Response(
                {"error": "شماره/نام کاربری یا رمز اشتباه است"},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if not user.is_active:
            return Response(
                {"error": "حساب کاربری غیرفعال است"},
                status=status.HTTP_403_FORBIDDEN,
            )

        return Response(
            {
                "tokens": get_tokens(user, remember_me=remember_me),
                "user": UserSerializer(user).data,
                "is_staff_user": user.is_staff_user,
            }
        )


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        refresh_token = request.data.get("refresh")
        if not refresh_token:
            return Response(
                {"error": "توکن اجباری است"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            token = RefreshToken(refresh_token)
            # فقط صاحب توکن می‌تواند آن را باطل کند
            if str(token.get(jwt_settings.USER_ID_CLAIM)) != str(request.user.pk):
                raise TokenError("not owner")
            token.blacklist()
        except TokenError:
            return Response(
                {"error": "توکن نامعتبر است"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {"message": "خروج موفق"},
            status=status.HTTP_200_OK,
        )


class UserProfileAPIView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user

    def get_serializer_class(self):
        if self.request.method in ["PUT", "PATCH"]:
            return UserProfileUpdateSerializer
        return UserProfileSerializer


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_password"

    @extend_schema(request=ChangePasswordSerializer)
    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = request.user
        if not user.check_password(serializer.validated_data["old_password"]):
            return Response(
                {"detail": "پسورد فعلی اشتباه است"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])
        return Response(
            {"detail": "پسورد با موفقیت تغییر کرد"}, status=status.HTTP_200_OK
        )



def _login_payload(user, remember_me=False):
    return {
        "tokens": get_tokens(user, remember_me=remember_me),
        "user": UserSerializer(user).data,
        "is_staff_user": user.is_staff_user,
    }


def _send_response():
    from django.conf import settings

    return Response(
        {
            "detail": "در صورت معتبر بودن شماره، کد تایید ارسال شد.",
            "code_length": OTP_LENGTH,
            "expires_in": settings.OTP_TTL_SECONDS,
            "resend_after": settings.OTP_RESEND_SECONDS,
        },
        status=status.HTTP_200_OK,
    )


class _OTPSendBase(GenericAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp_send"
    serializer_class = SendOTPSerializer
    fixed_purpose = None

    def post(self, request):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        phone = ser.validated_data["phone_number"]
        purpose = self.fixed_purpose or ser.validated_data.get("purpose")
        if not purpose:
            return Response(
                {"purpose": "الزامی است."}, status=status.HTTP_400_BAD_REQUEST
            )
        exists = User.objects.filter(phone_number=phone).exists()
        if purpose == PhoneOTP.PURPOSE_REGISTER:
            if exists:
                return Response(
                    {"phone_number": "این شماره موبایل قبلاً ثبت شده است."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            issue_otp(phone, purpose)
        else:
            # برای شماره‌ی ناشناس/غیرفعال کد صادر نمی‌شود، ولی پاسخ یکسان است
            # (جلوگیری از شمارش حساب‌ها).
            if User.objects.filter(phone_number=phone, is_active=True).exists():
                issue_otp(phone, purpose)
        return _send_response()


class OTPSendView(_OTPSendBase):
    """ارسال کد ۵رقمی: purpose = register | login | reset_password."""


class PasswordForgotView(_OTPSendBase):
    """فراموشی رمز: ارسال کد تایید به موبایل."""

    fixed_purpose = PhoneOTP.PURPOSE_RESET


class OTPLoginView(GenericAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_login"
    serializer_class = OTPLoginSerializer

    def post(self, request):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        phone = ser.validated_data["phone_number"]
        verify_otp(phone, PhoneOTP.PURPOSE_LOGIN, ser.validated_data["otp_code"])
        user = User.objects.filter(phone_number=phone).first()
        if not user:
            return Response(
                {"error": "حساب کاربری با این شماره وجود ندارد؛ ابتدا ثبت‌نام کنید."},
                status=status.HTTP_404_NOT_FOUND,
            )
        if not user.is_active:
            return Response(
                {"error": "حساب کاربری غیرفعال است"},
                status=status.HTTP_403_FORBIDDEN,
            )
        return Response(
            _login_payload(user, ser.validated_data.get("remember_me", False))
        )


class PasswordResetView(GenericAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_password"
    serializer_class = PasswordResetSerializer

    def post(self, request):
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError
        from rest_framework.exceptions import ValidationError
        from rest_framework_simplejwt.token_blacklist.models import (
            BlacklistedToken,
            OutstandingToken,
        )

        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        phone = ser.validated_data["phone_number"]
        user = User.objects.filter(phone_number=phone, is_active=True).first()
        # ابتدا کد (پاسخ یکسان برای شماره‌ی ناشناس)
        verify_otp(phone, PhoneOTP.PURPOSE_RESET, ser.validated_data["otp_code"])
        if not user:
            raise ValidationError({"otp_code": "کد نامعتبر یا منقضی شده است."})
        try:
            validate_password(ser.validated_data["new_password"], user)
        except DjangoValidationError as e:
            raise ValidationError({"new_password": list(e.messages)})
        from django.db import transaction
        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=user.pk, is_active=True)
            user.set_password(ser.validated_data["new_password"])
            user.credential_version += 1
            user.save(update_fields=["password", "credential_version"])
            # همهٔ نشست‌های قبلی باطل شوند (تا refresh قدیمی هم پذیرفته نشود).
            for t in OutstandingToken.objects.filter(user=user):
                BlacklistedToken.objects.get_or_create(token=t)
        return Response(
            {"detail": "رمز عبور با موفقیت تغییر کرد؛ با رمز جدید وارد شوید."}
        )


class TokenRefreshThrottledView(TokenRefreshView):
    """تمدید access با refresh (SimpleJWT) + محدودیت نرخ.
    کاربر غیرفعال یا refreshِ blacklist/منقضی ⇒ 401."""

    serializer_class = SessionTokenRefreshSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_refresh"


class SupportTicketListCreateView(generics.ListCreateAPIView):
    """تیکت‌های پشتیبانیِ خودِ کاربر (فهرست + ثبت). پاسخ توسط تیم فیتوپیا از پنل ادمین."""
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "support_ticket"

    def get_serializer_class(self):
        from .serializers import SupportTicketSerializer
        return SupportTicketSerializer

    def get_queryset(self):
        from .models import SupportTicket
        return SupportTicket.objects.filter(user=self.request.user)

    def get_throttles(self):
        return super().get_throttles() if self.request.method == "POST" else []

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)
