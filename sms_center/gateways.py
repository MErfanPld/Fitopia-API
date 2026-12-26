"""Free-text provider, deliberately separate from OTP/pattern messaging."""
import json
import os
import urllib.error
import urllib.request

from django.conf import settings
from django.utils.module_loading import import_string

from accounts.sms import MELIPAYAMAK_URL


class Rejected(Exception):
    """Provider explicitly rejected, or no usable configuration."""


class Uncertain(Exception):
    """Request may have been accepted; never retry automatically."""


def config(name, default=""):
    return getattr(settings, name, os.environ.get(name, default))


def backend_name():
    return config("SMS_CENTER_BACKEND", "melipayamak" if settings.SMS_BACKEND == "accounts.sms.melipayamak_backend" else "")


def ready():
    if str(config("SMS_CENTER_ENABLED", "false")).lower() not in ("true", "1"):
        return False
    name = backend_name()
    if name == "melipayamak":
        return bool(config("MELIPAYAMAK_API_KEY") and config("MELIPAYAMAK_FROM"))
    if name == "ippanel":
        return bool(config("SMS_CENTER_IPPANEL_TOKEN") and config("SMS_CENTER_IPPANEL_FROM"))
    # Explicit project-specific backend must return a real provider reference or raise.
    if name and "." in name and not name.startswith("accounts.sms."):
        if ".tests." in name and not settings.DEBUG:
            return False
        try:
            return callable(import_string(name))
        except (ImportError, ValueError):
            return False
    return False


def _post(url, data, headers=None):
    req = urllib.request.Request(
        url, data=json.dumps(data, ensure_ascii=False).encode(), method="POST",
        headers={"Accept": "application/json", "Content-Type": "application/json", **(headers or {})},
    )
    try:
        # Never follow HTTP redirects which could expose authorization credentials.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        opener = urllib.request.build_opener(NoRedirect)
        with opener.open(req, timeout=float(config("SMS_TIMEOUT_SECONDS", 8))) as response:
            if not 200 <= response.status < 300:
                raise Uncertain("unexpected-http")
            raw = response.read(65536)
    except urllib.error.HTTPError as exc:
        # 429 and 5xx are potentially ambiguous post-dispatch.
        if exc.code in (400, 401, 403, 404, 422):
            raise Rejected(f"http-{exc.code}") from None
        raise Uncertain(f"http-{exc.code}") from None
    except Exception:
        raise Uncertain("network-or-response-unknown") from None
    try:
        result = json.loads(raw)
    except (ValueError, UnicodeError):
        raise Uncertain("invalid-provider-response") from None
    if not isinstance(result, dict):
        raise Uncertain("unknown-provider-response")
    return result


def melipayamak(phone, message):
    data = _post(MELIPAYAMAK_URL.format(key=config("MELIPAYAMAK_API_KEY")),
                 {"from":config("MELIPAYAMAK_FROM"), "to":phone, "text":message})
    ref = data.get("recId", data.get("RecId", data.get("Value")))
    try:
        if int(str(ref).strip()) > 0:
            return str(ref)
        raise Rejected("provider-rejected")
    except (ValueError, TypeError):
        pass
    if str(data.get("status", data.get("Status", ""))).strip() == "ارسال موفق":
        return "accepted"
    raise Uncertain("missing-provider-id")


def ippanel(phone, message):
    # IPPanel Edge official webservice API (not the Faraz OTP endpoint).
    data = _post("https://edge.ippanel.com/v1/api/send", {
        "sending_type": "webservice", "from_number": config("SMS_CENTER_IPPANEL_FROM"),
        "message": message, "params": {"recipients": ["+98"+phone[1:]]},
    }, {"Authorization": config("SMS_CENTER_IPPANEL_TOKEN")})
    meta = data.get("meta")
    if isinstance(meta, dict) and meta.get("status") is False:
        raise Rejected("provider-rejected")
    body = data.get("data")
    ids = body.get("message_outbox_ids") if isinstance(body, dict) else None
    if isinstance(meta, dict) and meta.get("status") is True and isinstance(ids, list) and len(ids) == 1:
        try:
            if int(str(ids[0])) > 0:
                return str(ids[0])
        except (ValueError, TypeError):
            pass
    raise Uncertain("missing-provider-id")


def send(phone, message):
    if not ready():
        raise Rejected("not-configured")
    name = backend_name()
    fn = {"melipayamak": melipayamak, "ippanel": ippanel}.get(name)
    if fn is None:
        fn = import_string(name)
    ref = fn(phone, message)
    if not ref or not isinstance(ref, (str, int)):
        raise Uncertain("missing-provider-id")
    # Keep provider references only, never raw response bodies/exception details.
    ref = str(ref)
    if not all(c.isascii() and (c.isalnum() or c in "-_.") for c in ref) or len(ref) > 100:
        return "accepted"
    return ref
