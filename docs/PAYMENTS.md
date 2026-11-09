# Payments — Fitopia API

Flow: purchase → pending `PaymentTransaction` (amount from server, `expires_at`) → gateway session → user pays → gateway redirects to
`/api/subscriptions/payments/callback/<provider>/` → server-to-server verify (browser `Status` ignored) → amount + ownership check →
atomic, idempotent activation. Replays return the stored result. Gateway outage during verify keeps the transaction pending (503).
Expired pending transactions are closed by `python manage.py expire_payments` (run via cron/systemd timer) and on access.

Env: `PAYMENT_PROVIDER`, `ZARINPAL_MERCHANT_ID`, `ZARINPAL_SANDBOX`, `PAYMENT_PENDING_TTL_MINUTES`, `PAYMENT_GATEWAY_TIMEOUT`, `PAYMENT_RESULT_REDIRECT_URL`.

**Status:** the ZarinPal adapter is tested only against mocked HTTP. It has NOT been verified with real or sandbox credentials.
Missing for go-live: merchant id, sandbox test run, callback URL registered at the gateway.

## Test mode (`PAYMENT_MODE=test`)
بدون زرین‌پال، جریان کامل خرید را آزمایش می‌کند — **پرداخت بانکی واقعی نیست**.
- `POST /api/subscriptions/purchase/` ⇒ 202 `{payment_id, is_test:true, redirect_url:"/subscriptions/payment/test?payment_id=…"}` و یک `PaymentTransaction(provider="test", is_test=True, status=pending)` ساخته می‌شود.
- `POST /api/subscriptions/payments/<id>/test-complete/ {action: approve|fail|cancel}` (فقط مالک تراکنش، فقط در test mode؛ در غیر این صورت 404): بک‌اند تصمیم را ثبت و با همان `verify_and_activate` (قفل ردیف، اتمیک، ایدمپوتنت) اشتراک را فقط برای `approve` فعال می‌کند. `fail`/`cancel` نهایی‌اند.
- `GET /api/subscriptions/payments/` تاریخچهٔ تراکنش‌ها (با `is_test`)؛ `GET /payments/<id>/` وضعیت.
- `PAYMENT_MODE=production` بدون درگاه پیکربندی‌شده ⇒ 503 (هرگز fallback به test). مقدار نامعتبر ⇒ خطا هنگام راه‌اندازی.
- مهاجرت: `subscriptions/0004_test_payments` (فیلدهای `is_test`, `test_decision`، وضعیت `cancelled`).
⚠️ در سرور واقعی `PAYMENT_MODE=test` را فقط عمداً و موقت فعال کنید؛ هر کاربر لاگین‌شده می‌تواند بدون پرداخت اشتراک بگیرد.

## قرارداد sports-access (`GET /api/gym/<id>/sports-access/`)
علاوه بر `sports[].has_access`: `sports[].credits_per_session` (ثابت `tokens.models.CREDITS_PER_ENTRY`)، `credits{total,used,remaining}`، `access_reason` (`ok|login_required|no_subscription|expired_subscription|gym_not_in_plan|no_credits`)، `gym_plans[]` (فقط اشتراک‌های فعالِ شامل همین باشگاه). `GET /subscriptions/plans/?gym=<id>` نیز فیلتر می‌کند (۴۰۰ برای مقدار نامعتبر).
