from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError


class OptionalJWTAuthentication(JWTAuthentication):
    """
    برای endpointهای عمومی که با توکن معتبر رفتار شخصی‌سازی‌شده دارند.
    توکن منقضی/نامعتبر ⇒ کاربر ناشناس (به‌جای ۴۰۱)، تا اپی که توکن کهنه
    می‌فرستد بتواند صفحهٔ عمومی را ببیند و دوباره لاگین کند.
    """

    def authenticate(self, request):
        try:
            return super().authenticate(request)
        except (InvalidToken, TokenError):
            return None
