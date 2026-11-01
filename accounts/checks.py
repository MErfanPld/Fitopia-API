from django.conf import settings
from django.core.checks import Warning, register


@register()
def otp_fixed_code_check(app_configs, **kwargs):
    if getattr(settings, "OTP_FIXED_CODE", "") and not settings.DEBUG:
        return [
            Warning(
                "OTP_FIXED_CODE is set: every phone number can log in / reset "
                "its password with the fixed SMS code.",
                hint="Set OTP_FIXED_CODE='' and configure SMS_BACKEND before real use.",
                id="accounts.W001",
            )
        ]
    return []
