from django.conf import settings
from django.http import HttpResponse
from django.utils import translation


def _cors_origin(request):
    """
    اگر Origin در لیست مجاز باشد همان را برمی‌گرداند؛
    اگر لیست خالی باشد (dev) → *
    """
    origin = request.headers.get("Origin") or request.META.get("HTTP_ORIGIN")
    allowed = getattr(settings, "CORS_ALLOWED_ORIGINS", []) or []
    if not allowed:
        return "*"
    if origin and origin in allowed:
        return origin
    # بدون Origin (مثلاً Postman / اپ موبایل native) — هدر CORS لازم نیست
    return None


def _apply_cors(response, request):
    origin = _cors_origin(request)
    if origin:
        response["Access-Control-Allow-Origin"] = origin
        if origin != "*":
            response["Vary"] = "Origin"
            response["Access-Control-Allow-Credentials"] = "true"
    response["Access-Control-Allow-Methods"] = (
        "GET, POST, PUT, PATCH, DELETE, OPTIONS"
    )
    response["Access-Control-Allow-Headers"] = (
        "Accept, Accept-Language, Authorization, Content-Type, Origin, X-Requested-With, Idempotency-Key"
    )
    response["Access-Control-Expose-Headers"] = "Content-Type, Authorization"
    response["Access-Control-Max-Age"] = "86400"
    return response


class APICorsMiddleware:
    """CORS برای فرانت‌های React / پنل مربی / داشبورد."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == "OPTIONS":
            response = HttpResponse(status=204)
            return _apply_cors(response, request)

        response = self.get_response(request)
        return _apply_cors(response, request)


class ForcePersianMiddleware:
    """کل UI (ادمین) همیشه فارسی."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        translation.activate("fa")
        request.LANGUAGE_CODE = "fa"
        response = self.get_response(request)
        response["Content-Language"] = "fa"
        return response
