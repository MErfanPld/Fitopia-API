"""
آداپتور درگاه پرداخت وندار (IPG نسخهٔ ۴) برای PaymentProvider.

فقط با PAYMENT_PROVIDER=vandar و VANDAR_API_KEY در env فعال می‌شود (کلید هرگز در کد/لاگ نیست).
با mock تست شده؛ اولین پرداخت واقعی باید با مبلغ کم روی سرور تست شود.

واحد مبلغ:
  - مبالغ فیتوپیا (Plan.price / CoachPlan.price / txn.amount) **تومان** است.
  - وندار در send مبلغ را **ریال** می‌گیرد (حداقل ۱۰۰۰ ریال) ⇒ ×۱۰.
  - مبلغ پاسخ verify هم ریال است (همان واحد send)؛ فقط اگر دقیقاً برابر مبلغ ریالی ارسالی باشد موفق است.

جریان:
  initiate → POST https://ipg.vandar.io/api/v4/send  ⇒ token ⇒ ریدایرکت به https://ipg.vandar.io/v4/{token}
  callback → ?token=...&payment_status=OK|FAILED  (payment_status نادیده گرفته می‌شود؛ فقط token برای پیدا کردن تراکنش)
  verify   → POST https://ipg.vandar.io/api/v4/verify {api_key, token}  — برای هر تراکنش فقط یک‌بار پاسخ می‌دهد.
  اگر verify شکست خورد ولی سرویس transaction نشان دهد پرداخت در بانک انجام شده (احتمالاً verify قبلی جواب داده
  ولی پاسخ به ما نرسیده)، تراکنش pending می‌ماند (GatewayError) و در لاگ برای بررسی دستی علامت می‌خورد؛ هرگز موفق فرض نمی‌شود.
"""
import json
import logging
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation

from ..payments import GatewayError, InitiateResult, PaymentProvider, VerifyResult

logger = logging.getLogger(__name__)

BASE = "https://ipg.vandar.io"
LIMIT_MESSAGES = {
    "IPG_TRANSACTION_AMOUNT_LIMIT_EXCEEDED": "مبلغ این پرداخت از سقف مجاز هر تراکنش درگاه بیشتر است.",
    "IPG_DAILY_TRANSACTION_COUNT_LIMIT_EXCEEDED": "سقف تعداد پرداخت‌های امروز درگاه پر شده است؛ بعداً تلاش کنید.",
    "IPG_DAILY_TRANSACTION_AMOUNT_LIMIT_EXCEEDED": "سقف مبلغ پرداخت‌های امروز درگاه پر شده است؛ بعداً تلاش کنید.",
}


class VandarGatewayError(GatewayError):
    """خطای وندار با پیام قابل نمایش به کاربر (مثلاً عبور از سقف تراکنش)."""

    def __init__(self, msg, user_message=""):
        super().__init__(msg)
        self.user_message = user_message


def to_rial(toman) -> int:
    return int(toman) * 10


def _int_amount(value):
    """amount ممکن است عدد یا رشته‌ای مثل "10000.00" باشد."""
    try:
        d = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None
    return int(d) if d == d.to_integral_value() else None


class VandarProvider(PaymentProvider):
    name = "vandar"

    def __init__(self, api_key: str, timeout: float = 10):
        self.api_key = api_key
        self.timeout = timeout

    def _post(self, path: str, payload: dict) -> tuple:
        body = {"api_key": self.api_key, **payload}
        req = urllib.request.Request(
            f"{BASE}{path}", data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310 (fixed https host)
                return resp.status, json.loads(resp.read().decode("utf-8", "replace") or "{}")
        except urllib.error.HTTPError as exc:
            # وندار خطاهای منطقی را با 4xx و بدنهٔ JSON برمی‌گرداند؛ 5xx = نامعلوم
            if exc.code >= 500:
                logger.error("Vandar %s http %s", path, exc.code)
                raise GatewayError(f"vandar http {exc.code}") from None
            try:
                return exc.code, json.loads(exc.read().decode("utf-8", "replace") or "{}")
            except ValueError:
                raise GatewayError(f"vandar http {exc.code}") from None
        except Exception as exc:  # شبکه/timeout — جزئیات (ممکن است شامل کلید باشد) لاگ نمی‌شود
            logger.error("Vandar request %s failed (%s)", path, type(exc).__name__)
            raise GatewayError("vandar unreachable") from None

    @staticmethod
    def _errors(data) -> str:
        errs = data.get("errors") if isinstance(data, dict) else None
        if isinstance(errs, list):
            return " | ".join(str(e) for e in errs)[:300]
        if isinstance(errs, dict):
            return " | ".join(f"{k}: {v}" for k, v in errs.items())[:300]
        return str((data or {}).get("message", ""))[:300] if isinstance(data, dict) else ""

    # ── PaymentProvider ─────────────────────────────────────────
    def initiate(self, txn, callback_url):
        payload = {
            "amount": to_rial(txn.amount),
            "callback_url": callback_url,
            "factorNumber": f"{txn._meta.model_name}-{txn.pk}",
            "description": f"Fitopia — {getattr(txn.plan, 'name', 'plan')}"[:255],
        }
        mobile = (getattr(txn.user, "phone_number", "") or "").strip()
        if mobile.startswith("09") and len(mobile) == 11:
            payload["mobile_number"] = mobile
        status, data = self._post("/api/v4/send", payload)
        token = data.get("token") if isinstance(data, dict) else None
        if status == 200 and data.get("status") == 1 and token:
            return InitiateResult(authority=str(token), redirect_url=f"{BASE}/v4/{token}")
        errs = self._errors(data)
        logger.error("Vandar send rejected (http=%s): %s", status, errs)
        user_msg = next((m for code, m in LIMIT_MESSAGES.items() if code in errs), "")
        raise VandarGatewayError("vandar send rejected", user_message=user_msg)

    def extract_authority(self, request):
        return request.query_params.get("token") or (request.data.get("token") if hasattr(request, "data") else None)

    def verify(self, txn):
        expected = to_rial(txn.amount)
        status, data = self._post("/api/v4/verify", {"token": txn.authority})
        if not isinstance(data, dict):
            raise GatewayError("vandar malformed verify response")
        if status == 200 and data.get("status") == 1:
            paid = _int_amount(data.get("amount"))
            trans_id = str(data.get("transId") or "")
            if paid == expected and trans_id:
                return VerifyResult(ok=True, amount=int(txn.amount), ref_id=trans_id)
            # مبلغ/واحد نامطابق: موفق حساب نمی‌شود؛ برای بررسی/استرداد دستی لاگ می‌شود
            logger.error("Vandar verify amount mismatch for %s #%s: expected %s rial, got %r (transId=%s)",
                         txn._meta.model_name, txn.pk, expected, data.get("amount"), trans_id)
            return VerifyResult(ok=False, amount=0, ref_id=trans_id)
        # verify ناموفق. شاید verify قبلی موفق بوده ولی پاسخش به ما نرسیده (verify فقط یک‌بار جواب می‌دهد):
        try:
            t_status, info = self._post("/api/v4/transaction", {"token": txn.authority})
        except GatewayError:
            raise
        paid_at_bank = isinstance(info, dict) and info.get("status") == 1 and info.get("transId")
        if paid_at_bank and _int_amount(info.get("amount")) == expected:
            logger.error("Vandar: verify failed but transaction shows payment for %s #%s (transId=%s) — manual reconciliation needed",
                         txn._meta.model_name, txn.pk, info.get("transId"))
            raise GatewayError("vandar verify/transaction mismatch")  # pending بماند، موفق فرض نشود
        logger.info("Vandar verify failed for %s #%s: %s", txn._meta.model_name, txn.pk, self._errors(data))
        return VerifyResult(ok=False, amount=0, ref_id="")
