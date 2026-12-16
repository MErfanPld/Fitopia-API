from datetime import datetime
import re

import jdatetime
from django import forms
from django.utils import timezone
from django.utils.dateparse import parse_date

DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def jalali(value, fmt="%Y/%m/%d"):
    if not value:
        return ""
    if isinstance(value, datetime):
        if timezone.is_aware(value):
            value = timezone.localtime(value)
        result = jdatetime.datetime.fromgregorian(datetime=value, locale=jdatetime.FA_LOCALE)
    else:
        result = jdatetime.date.fromgregorian(date=value, locale=jdatetime.FA_LOCALE)
    return result.strftime(fmt).translate(DIGITS)


def panel_date(value):
    """Accept Jalali form input and preserve existing ISO report links."""
    match = re.fullmatch(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", value.strip())
    if match and int(match[1]) < 1700:
        return jdatetime.date(*map(int, match.groups())).togregorian()
    return parse_date(value)


class JalaliDateTimeField(forms.DateTimeField):
    def __init__(self, **kwargs):
        super().__init__(widget=forms.TextInput(attrs={
            "data-jdp": "true", "placeholder": "۱۴۰۴/۰۱/۰۱ ۱۲:۳۰",
            "dir": "ltr", "autocomplete": "off",
        }), error_messages={"invalid": "تاریخ شمسی و ساعت معتبر وارد کنید."}, **kwargs)

    def prepare_value(self, value):
        if isinstance(value, datetime):
            return jalali(value, "%Y/%m/%d %H:%M")
        return value

    def to_python(self, value):
        if isinstance(value, str) and value.strip():
            match = re.fullmatch(r"(\d{4}[/-]\d{1,2}[/-]\d{1,2})[ T](\d{1,2}):(\d{2})", value.strip())
            if match:
                try:
                    day = panel_date(match[1])
                    if day:
                        value = datetime(day.year, day.month, day.day, int(match[2]), int(match[3]))
                except (ValueError, OverflowError):
                    raise forms.ValidationError(self.error_messages["invalid"], code="invalid")
            elif "/" in value or re.match(r"^1[0-6]\d{2}-", value.strip()):
                raise forms.ValidationError(self.error_messages["invalid"], code="invalid")
        return super().to_python(value)
