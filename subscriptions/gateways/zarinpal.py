"""
آداپتور ZarinPal (API نسخهٔ ۴) برای PaymentProvider.

⚠️ فقط وقتی فعال می‌شود که صاحب محصول PAYMENT_PROVIDER=zarinpal و ZARINPAL_MERCHANT_ID را
در env بگذارد. این آداپتور با mock تست شده و **با درگاه واقعی/sandbox تست نشده** است
(merchant id در دسترس نبود). واحد مبلغ: تومان (currency=IRT).

جریان:
  initiate → POST .../pg/v4/payment/request.json  ⇒ authority ⇒ ریدایرکت به StartPay/<authority>
  verify   → POST .../pg/v4/payment/verify.json {merchant_id, amount, authority}
درگاه خودش مبلغ ارسالی را با مبلغ پرداخت‌شده تطبیق می‌دهد؛ code 100 (تازه تایید) و 101
(قبلاً تایید) موفق‌اند. پارامتر Status مرورگر **نادیده** گرفته می‌شود.
"""
import json
import logging
import urllib.error
import urllib.request

from django.conf import settings

from ..payments import GatewayError, InitiateResult, PaymentProvider, VerifyResult

logger = logging.getLogger(__name__)

HOSTS = {
    False: "https://payment.zarinpal.com",
    True: "https://sandbox.zarinpal.com",
}


class ZarinPalProvider(PaymentProvider):
    name = "zarinpal"

    def __init__(self, merchant_id: str, sandbox: bool = False, timeout: float = 10):
        self.merchant_id = merchant_id
        self.sandbox = sandbox
        self.timeout = timeout

    @property
    def host(self):
        return HOSTS[bool(self.sandbox)]

    def _post(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            f"{self.host}{path}", data=json.dumps(payload).encode(), method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
                return json.loads(resp.read().decode("utf-8", "replace") or "{}")
        except urllib.error.HTTPError as exc:
            # ZarinPal خطاهای منطقی را با HTTP 4xx و بدنهٔ JSON می‌دهد
            try:
                return json.loads(exc.read().decode("utf-8", "replace") or "{}")
            except ValueError:
                raise GatewayError(f"zarinpal http {exc.code}") from None
        except Exception as exc:  # شبکه/timeout؛ متن خطا ممکن است شامل merchant id باشد
            logger.error("ZarinPal request failed (%s)", type(exc).__name__)
            raise GatewayError("zarinpal network error") from None

    @staticmethod
    def _code(data: dict):
        d = data.get("data")
        if isinstance(d, dict) and "code" in d:
            return d.get("code"), d
        err = data.get("errors")
        if isinstance(err, dict):
            return err.get("code"), {}
        return None, {}

    def initiate(self, txn, callback_url):
        data = self._post("/pg/v4/payment/request.json", {
            "merchant_id": self.merchant_id,
            "amount": int(txn.amount),
            "currency": "IRT",
            "callback_url": callback_url,
            "description": f"Fitopia plan #{txn.plan_id}",
        })
        code, d = self._code(data)
        authority = (d or {}).get("authority")
        if code != 100 or not authority:
            logger.error("ZarinPal initiate rejected (code=%s)", code)
            raise GatewayError("zarinpal initiate rejected")
        return InitiateResult(authority=authority, redirect_url=f"{self.host}/pg/StartPay/{authority}")

    def extract_authority(self, request):
        return request.query_params.get("Authority") or request.data.get("Authority")

    def verify(self, txn):
        data = self._post("/pg/v4/payment/verify.json", {
            "merchant_id": self.merchant_id,
            "amount": int(txn.amount),
            "authority": txn.authority,
        })
        code, d = self._code(data)
        if code in (100, 101):
            return VerifyResult(ok=True, amount=int(txn.amount), ref_id=str(d.get("ref_id", "")))
        if code is None:
            raise GatewayError("zarinpal malformed response")  # نامعلوم ⇒ pending بماند و دوباره تلاش شود
        return VerifyResult(ok=False, amount=0, ref_id="")
