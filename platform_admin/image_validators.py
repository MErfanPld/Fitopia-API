"""محدودیت حجم و فرمت تصاویر آپلود."""
from django.core.exceptions import ValidationError

MAX_IMAGE_BYTES = 600 * 1024  # 600 KB
ALLOWED_IMAGE_CONTENT_TYPES = {
    "image/png",
    "image/webp",
    "image/x-png",
}
ALLOWED_IMAGE_EXTENSIONS = {".png", ".webp"}

IMAGE_HELP = "حداکثر ۶۰۰ کیلوبایت — فقط فرمت PNG یا WebP"


def validate_upload_image(file_obj):
    if not file_obj:
        return file_obj

    name = (getattr(file_obj, "name", "") or "").lower()
    content_type = (getattr(file_obj, "content_type", "") or "").lower()

    ext_ok = any(name.endswith(ext) for ext in ALLOWED_IMAGE_EXTENSIONS)
    type_ok = content_type in ALLOWED_IMAGE_CONTENT_TYPES or content_type == ""

    if not ext_ok and content_type not in ALLOWED_IMAGE_CONTENT_TYPES:
        raise ValidationError(
            "فرمت مجاز نیست. فقط PNG یا WebP آپلود کنید."
        )
    if content_type and content_type not in ALLOWED_IMAGE_CONTENT_TYPES and not ext_ok:
        raise ValidationError(
            "فرمت مجاز نیست. فقط PNG یا WebP آپلود کنید."
        )

    size = getattr(file_obj, "size", None)
    if size is not None and size > MAX_IMAGE_BYTES:
        raise ValidationError(
            f"حجم فایل بیش از ۶۰۰ کیلوبایت است ({size // 1024} KB). "
            "تصویر را فشرده کنید و دوباره تلاش کنید."
        )
    return file_obj
