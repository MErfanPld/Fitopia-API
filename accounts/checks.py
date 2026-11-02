from django.conf import settings
from django.core.checks import Error, Warning, register


@register()
def otp_checks(app_configs, **kwargs):
    out = []
    if getattr(settings, "OTP_DEV_FIXED_CODE", "") and not getattr(settings, "OTP_DEV_CODE_ALLOWED", False):
        out.append(Error("OTP_DEV_FIXED_CODE must not be used outside DEBUG/tests.", id="accounts.E001"))
    if (
        not settings.DEBUG
        and not getattr(settings, "TESTING", False)
        and getattr(settings, "SMS_BACKEND", "") == "accounts.sms.console_backend"
    ):
        out.append(
            Warning(
                "No real SMS backend configured: OTP registration/login/password "
                "recovery will return 503 until SMS_BACKEND points to a real sender.",
                id="accounts.W002",
            )
        )
    if getattr(settings, "OTP_TEST_PHONES", ()) and getattr(settings, "OTP_TEST_CODE", ""):
        out.append(
            Warning(
                "OTP_TEST_PHONES is set: a fixed OTP is accepted for those phone numbers "
                "(never list real users). Remove OTP_TEST_PHONES/OTP_TEST_CODE once a real SMS backend exists.",
                id="accounts.W004",
            )
        )
    if settings.DEBUG and getattr(settings, "DEBUG_FROM_DEFAULT", False) and not getattr(settings, "TESTING", False):
        out.append(
            Warning(
                "DJANGO_DEBUG is not set, so DEBUG defaults to true (insecure). "
                "Set DJANGO_DEBUG=false and DJANGO_SECRET_KEY in production.",
                id="accounts.W003",
            )
        )
    return out
