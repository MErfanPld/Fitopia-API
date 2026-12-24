"""Validate newly uploaded panel images by actual bytes, not filename alone."""
from pathlib import Path
import warnings

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from PIL import Image, UnidentifiedImageError

MAX_IMAGE_BYTES = 600 * 1024
MAX_IMAGE_PIXELS = 20_000_000
ALLOWED_IMAGE_CONTENT_TYPES = {"image/png", "image/webp", "image/x-png"}
ALLOWED_IMAGE_EXTENSIONS = {".png", ".webp"}
IMAGE_HELP = "حداکثر ۶۰۰ کیلوبایت — فقط فرمت PNG یا WebP"


def validate_upload_image(file_obj):
    if not file_obj:
        return file_obj
    # Existing media are read-only unless replaced. Do not reject legacy JPEGs
    # when an operator edits an unrelated field.
    if not isinstance(file_obj, UploadedFile):
        return file_obj
    ext = Path(getattr(file_obj, "name", "")).suffix.lower()
    mime = (getattr(file_obj, "content_type", "") or "").lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS or (mime and mime not in ALLOWED_IMAGE_CONTENT_TYPES):
        raise ValidationError("فرمت مجاز نیست. فقط PNG یا WebP آپلود کنید.")
    if file_obj.size > MAX_IMAGE_BYTES:
        raise ValidationError(f"حجم فایل بیش از ۶۰۰ کیلوبایت است ({file_obj.size // 1024} KB). تصویر را فشرده کنید.")
    allowed_format = "PNG" if ext == ".png" else "WEBP"
    try:
        file_obj.seek(0)
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(file_obj, formats=[allowed_format]) as image:
                if image.format != allowed_format or image.width * image.height > MAX_IMAGE_PIXELS:
                    raise ValueError("Invalid image dimensions or format.")
                image.verify()
        file_obj.seek(0)
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError,
            Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValidationError("فایل تصویر سالم یا معتبر نیست.") from None
    finally:
        try:
            file_obj.seek(0)
        except (OSError, ValueError):
            pass
    return file_obj
