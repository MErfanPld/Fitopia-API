# Payments — Fitopia API

Flow: purchase → pending `PaymentTransaction` (amount from server, `expires_at`) → gateway session → user pays → gateway redirects to
`/api/subscriptions/payments/callback/<provider>/` → server-to-server verify (browser `Status` ignored) → amount + ownership check →
atomic, idempotent activation. Replays return the stored result. Gateway outage during verify keeps the transaction pending (503).
Expired pending transactions are closed by `python manage.py expire_payments` (run via cron/systemd timer) and on access.

Env: `PAYMENT_PROVIDER`, `ZARINPAL_MERCHANT_ID`, `ZARINPAL_SANDBOX`, `PAYMENT_PENDING_TTL_MINUTES`, `PAYMENT_GATEWAY_TIMEOUT`, `PAYMENT_RESULT_REDIRECT_URL`.

**Status:** the ZarinPal adapter is tested only against mocked HTTP. It has NOT been verified with real or sandbox credentials.
Missing for go-live: merchant id, sandbox test run, callback URL registered at the gateway.
