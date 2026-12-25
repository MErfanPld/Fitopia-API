"""One-time, staff-only password recovery; never changes another user's gym grants."""
import hmac
from datetime import timedelta

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from accounts.models import PhoneOTP
from accounts import otp
from accounts.serializers import PasswordResetSerializer, SendOTPSerializer
from accounts.views import _send_response
from users.models import User
from .permissions import active_staff_accesses

PURPOSE = PhoneOTP.PURPOSE_GYM_RESET


def _credential_hash(user, code):
    # Bound to both the particular account and credential generation; reassigning
    # a phone or already completing another recovery invalidates this OTP.
    return otp._hash(user.phone_number, f"{PURPOSE}:{user.pk}:{user.credential_version}", code)


def _recoverable_user(phone):
    # This route must not be used to reset platform administrative accounts.
    user = User.objects.select_for_update().filter(
        phone_number=phone, is_active=True, is_staff_user=True, is_staff=False, is_superuser=False,
    ).first()
    if not user or not active_staff_accesses(user).exists():
        return None
    return user


class GymPasswordForgotView(GenericAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp_send"
    serializer_class = SendOTPSerializer

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone = serializer.validated_data["phone_number"]
        # Password recovery has a single durable DB source of truth (not Redis
        # fallback) and row locks to keep issuance/consumption serialized.
        with transaction.atomic():
            user = _recoverable_user(phone)
            if not user:
                return _send_response()
            now = timezone.now()
            last = PhoneOTP.objects.filter(phone_number=phone, purpose=PURPOSE).first()
            # Same generic response on cooldown; account existence must not be
            # disclosed by an otherwise distinguishable 429 for known phones.
            if last and last.created_at > now - timedelta(seconds=otp._cooldown()):
                return _send_response()
            # Per-phone hourly cap complements the anonymous IP throttle even
            # when callers are distributed across workers/proxies.
            if PhoneOTP.objects.filter(phone_number=phone, purpose=PURPOSE,
                    created_at__gte=now - timedelta(hours=1)).count() >= 6:
                return _send_response()
            code = otp._new_code(phone)
            PhoneOTP.objects.filter(phone_number=phone, purpose=PURPOSE,
                                    consumed_at__isnull=True).update(consumed_at=now)
            issued = PhoneOTP.objects.create(
                phone_number=phone, purpose=PURPOSE, code_hash=_credential_hash(user, code),
                expires_at=now + timedelta(seconds=otp._ttl()),
            )
        # Delivery failure is logged and this particular code invalidated by
        # _send. Keep the same public response rather than expose account state.
        try:
            otp._send(phone, PURPOSE, code, lambda: PhoneOTP.objects.filter(pk=issued.pk).update(
                consumed_at=timezone.now()
            ))
        except otp.ServiceUnavailable:
            pass
        return _send_response()


class GymPasswordResetView(GenericAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_password"
    serializer_class = PasswordResetSerializer

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        phone = data["phone_number"]
        code = str(data["otp_code"]).strip().translate(otp._PERSIAN)
        invalid = {"otp_code": otp.INVALID_MSG}
        if len(code) != otp.OTP_LENGTH or not code.isascii() or not code.isdigit():
            raise ValidationError(invalid)
        error = invalid
        # Do not raise a validation error inside atomic: rejected attempts must
        # persist, including under repeated or parallel guesses.
        with transaction.atomic():
            user = _recoverable_user(phone)
            if user:
                now = timezone.now()
                current = PhoneOTP.objects.select_for_update().filter(
                    phone_number=phone, purpose=PURPOSE, consumed_at__isnull=True,
                    expires_at__gt=now, attempts__lt=otp._max_attempts(),
                ).first()
                if current:
                    current.attempts += 1
                    current.save(update_fields=["attempts"])
                    if hmac.compare_digest(current.code_hash, _credential_hash(user, code)):
                        try:
                            validate_password(data["new_password"], user)
                        except DjangoValidationError as exc:
                            error = {"new_password": exc.messages}
                        else:
                            current.consumed_at = now
                            current.save(update_fields=["consumed_at"])
                            user.set_password(data["new_password"])
                            user.credential_version += 1
                            user.save(update_fields=["password", "credential_version"])
                            # Blacklist old refresh tokens; the version also
                            # immediately rejects all old access and WS tickets.
                            for token in OutstandingToken.objects.filter(user=user):
                                BlacklistedToken.objects.get_or_create(token=token)
                            error = None
        if error:
            raise ValidationError(error)
        return Response({"detail": "رمز عبور با موفقیت تغییر کرد؛ با رمز جدید وارد شوید."})
