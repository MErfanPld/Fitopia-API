"""بارگذاری ساده‌ی فایل .env (بدون وابستگی). متغیرهای واقعی محیط (systemd/export) همیشه برنده‌اند."""
import os
from pathlib import Path


def parse_env(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not key.replace("_", "").isalnum():
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:  # توضیح انتهای خط (فقط برای مقدارهای بدون کوتیشن)
            value = value.split(" #", 1)[0].rstrip()
        out[key] = value
    return out


def load_env_file(path) -> int:
    p = Path(path)
    if os.environ.get("DJANGO_SKIP_DOTENV") or not p.is_file():
        return 0
    n = 0
    for k, v in parse_env(p.read_text(encoding="utf-8")).items():
        if k not in os.environ:
            os.environ[k] = v
            n += 1
    return n
