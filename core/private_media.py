"""
تحویل امن فایل‌های خصوصی (آواتار کاربر، عکس شاگرد/پیشرفت، عکس مشتری باشگاه، پست‌های مربی).

مدل امنیتی:
- سریالایزر فقط برای کسی که قبلاً به شیء دسترسی دارد (کوئری‌ست‌ها فیلتر مالکیت دارند)
  یک URL امضاشده و زمان‌دار می‌سازد: /api/media/private/<path>?s=<signature>
- view تحویل، امضا (مسیر + انقضا) را بررسی می‌کند؛ بدون امضای معتبر ⇒ 403.
- تصاویر عمومی بازاریابی (gyms/*, uploads/gym/cover, uploads/sliders) همچنان از /media/ می‌آیند.
- Nginx باید دسترسی مستقیم /media/ به پیشوندهای PRIVATE_PREFIXES را ببندد (docs/deployment).
"""
import mimetypes
import os
from urllib.parse import quote

from django.conf import settings
from django.core import signing
from django.http import FileResponse, Http404, HttpResponse
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

PRIVATE_PREFIXES = (
    "uploads/user/avatar/",
    "uploads/coach/students/",
    "uploads/coach/progress/",
    "uploads/coach/posts/",
    "uploads/coach/receipts/",
    "uploads/gym/customers/",
)
SALT = "fitopia.private-media"
MAX_AGE = int(getattr(settings, "PRIVATE_MEDIA_URL_TTL", 3600))
ALLOWED_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                 ".webp": "image/webp", ".gif": "image/gif"}


def is_private_path(relpath: str) -> bool:
    return relpath.startswith(PRIVATE_PREFIXES)


def sign_path(relpath: str) -> str:
    return signing.dumps(relpath, salt=SALT, compress=False)


def build_private_url(relpath: str, request=None) -> str:
    url = f"/api/media/private/{quote(relpath)}?s={sign_path(relpath)}"
    return request.build_absolute_uri(url) if request else url


class PrivateImageField(serializers.ImageField):
    """ImageField که خروجی را به URL امضاشدهٔ خصوصی تبدیل می‌کند (ورودی/آپلود بدون تغییر)."""

    def to_representation(self, value):
        if not value:
            return None
        name = getattr(value, "name", str(value))
        if not is_private_path(name):  # فایل قدیمی/مسیر نامعمول → همان رفتار قبلی
            return super().to_representation(value)
        return build_private_url(name, self.context.get("request"))


class PrivateMediaView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, path):
        relpath = os.path.normpath(path).replace("\\", "/")
        if relpath != path or relpath.startswith(("/", "..")) or ".." in relpath.split("/"):
            raise Http404
        if not is_private_path(relpath):
            raise Http404
        token = request.query_params.get("s", "")
        try:
            signed = signing.loads(token, salt=SALT, max_age=MAX_AGE)
        except signing.BadSignature:
            return HttpResponse(status=403)
        if signed != relpath:
            return HttpResponse(status=403)
        ext = os.path.splitext(relpath)[1].lower()
        ctype = ALLOWED_TYPES.get(ext)
        if ctype is None:
            raise Http404
        full = os.path.join(str(settings.MEDIA_ROOT), relpath)
        if not os.path.isfile(full):
            raise Http404
        if getattr(settings, "PRIVATE_MEDIA_USE_ACCEL", False):
            resp = HttpResponse(content_type=ctype)
            resp["X-Accel-Redirect"] = f"{settings.PRIVATE_MEDIA_ACCEL_PREFIX}{relpath}"
        else:
            resp = FileResponse(open(full, "rb"), content_type=ctype)
        resp["Cache-Control"] = "private, max-age=300"
        resp["X-Content-Type-Options"] = "nosniff"
        resp["Content-Disposition"] = "inline"
        return resp
