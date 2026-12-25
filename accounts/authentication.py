from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError, AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.settings import api_settings
from django.contrib.auth import get_user_model


def token_version_matches(user, token):
    return user.credential_version == token.get("credential_version", 0)


class SessionRefreshToken(RefreshToken):
    @classmethod
    def for_user(cls, user):
        token = super().for_user(user)
        token["credential_version"] = user.credential_version
        return token


class SessionJWTAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if not token_version_matches(user, validated_token):
            raise AuthenticationFailed("نشست قبلی باطل شده است؛ دوباره وارد شوید.", code="session_revoked")
        return user


class SessionTokenRefreshSerializer(TokenRefreshSerializer):
    token_class = SessionRefreshToken

    def validate(self, attrs):
        refresh = self.token_class(attrs["refresh"])
        user = get_user_model().objects.filter(
            **{api_settings.USER_ID_FIELD: refresh.get(api_settings.USER_ID_CLAIM)}, is_active=True,
        ).first()
        if not user or not token_version_matches(user, refresh):
            raise AuthenticationFailed("نشست قبلی باطل شده است؛ دوباره وارد شوید.", code="session_revoked")
        return super().validate(attrs)



class OptionalJWTAuthentication(SessionJWTAuthentication):
    """
    برای endpointهای عمومی که با توکن معتبر رفتار شخصی‌سازی‌شده دارند.
    توکن منقضی/نامعتبر ⇒ کاربر ناشناس (به‌جای ۴۰۱)، تا اپی که توکن کهنه
    می‌فرستد بتواند صفحهٔ عمومی را ببیند و دوباره لاگین کند.
    """

    def authenticate(self, request):
        try:
            return super().authenticate(request)
        except (InvalidToken, TokenError, AuthenticationFailed):
            return None

# Keep the existing Swagger bearer scheme when the credential-version-aware
# authentication class replaces SimpleJWT's base class.
from drf_spectacular.contrib.rest_framework_simplejwt import SimpleJWTScheme


class SessionJWTScheme(SimpleJWTScheme):
    target_class = "accounts.authentication.SessionJWTAuthentication"
    match_subclasses = True
