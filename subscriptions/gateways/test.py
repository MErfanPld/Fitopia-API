"""
درگاه آزمایشی (PAYMENT_MODE=test) — فقط برای تست جریان کامل خرید بدون درگاه واقعی.

- کاملاً سمت بک‌اند کنترل می‌شود: مرورگر هیچ‌وقت وضعیت را تعیین نمی‌کند؛ فقط endpoint
  `payments/<id>/test-complete/` (احراز هویت‌شده، فقط مالک تراکنش، فقط وقتی PAYMENT_MODE=test)
  تصمیم را روی تراکنش ثبت می‌کند و سپس همان مسیر verify_and_activate اجرا می‌شود.
- تراکنش‌ها با is_test=True و provider="test" علامت می‌خورند و هیچ‌گاه پرداخت بانکی واقعی نیستند.
"""
import uuid

from ..payments import InitiateResult, PaymentProvider, VerifyResult


class TestProvider(PaymentProvider):
    __test__ = False  # pytest/unittest collection guard
    name = "test"

    def initiate(self, txn, callback_url):
        authority = f"TEST-{uuid.uuid4().hex}"
        # مسیر نسبی فرانت؛ صفحهٔ تأیید آزمایشی
        return InitiateResult(authority=authority, redirect_url=f"/subscriptions/payment/test?payment_id={txn.pk}")

    def extract_authority(self, request):
        return None  # callback واقعی ندارد

    def verify(self, txn):
        ok = txn.test_decision == "approved" and txn.is_test
        return VerifyResult(ok=ok, amount=txn.amount if ok else 0, ref_id=f"TEST-{txn.pk}" if ok else "")
