import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from django.core.exceptions import ValidationError


def validate_video(upload):
    if upload.size > 100 * 1024 * 1024:
        raise ValidationError("حداکثر حجم ویدیو ۱۰۰ مگابایت است.")
    if getattr(upload, "_committed", False):
        return
    signature = upload.read(12)
    upload.seek(0)
    suffix = Path(upload.name).suffix.lower()
    if suffix == ".mp4" and signature[4:8] == b"ftyp":
        return
    if suffix == ".webm" and signature.startswith(b"\x1a\x45\xdf\xa3"):
        return
    raise ValidationError("فایل معتبر MP4 یا WebM انتخاب کنید.")


def embed_url(url):
    """Only build frames for known providers, never accept arbitrary iframe markup."""
    parts = urlsplit(url)
    host = parts.hostname
    path = parts.path.strip("/")
    key = ""
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        if path == "watch":
            key = parse_qs(parts.query).get("v", [""])[0]
        elif path.startswith(("embed/", "shorts/")):
            key = path.split("/")[-1]
    elif host == "youtu.be":
        key = path
    elif host in {"aparat.com", "www.aparat.com"} and re.fullmatch(r"v/[a-zA-Z0-9_-]+", path):
        return f"https://www.aparat.com/video/video/embed/videohash/{path[2:]}/vt/frame"
    if re.fullmatch(r"[a-zA-Z0-9_-]{11}", key):
        return f"https://www.youtube-nocookie.com/embed/{key}"
    return None


def validate_video_url(url):
    parts = urlsplit(url)
    if parts.scheme != "https" or not (embed_url(url) or parts.path.lower().endswith((".mp4", ".webm"))):
        raise ValidationError("لینک HTTPS مستقیم MP4 یا WebM یا لینک ویدیوی آپارات یا یوتیوب وارد کنید.")
