from django import template
from platform_admin.jalali import jalali

register = template.Library()
register.filter("jalali", jalali)


@register.filter
def money(value):
    """۲۵۰۰۰۰۰ → 2,500,000 (جداکنندهٔ هزارگان؛ locale فارسی گروه‌بندی ندارد)."""
    try:
        return f"{int(round(float(value))):,}"
    except (TypeError, ValueError):
        return value


@register.simple_tag(takes_context=True)
def qs(context, **overrides):
    """query-string فعلی با جایگزینی/حذف پارامترها (مقدار None یا '' ⇒ حذف)."""
    from urllib.parse import urlencode

    params = context["request"].GET.copy()
    for k, v in overrides.items():
        if v in (None, ""):
            params.pop(k, None)
        else:
            params[k] = v
    out = urlencode(params, doseq=True)
    return "?" + out if out else "?"


@register.simple_tag
def page_window(page_obj, around=2):
    """شماره صفحات اطراف صفحهٔ جاری (برای pagination)."""
    cur, total = page_obj.number, page_obj.paginator.num_pages
    return [n for n in range(max(1, cur - around), min(total, cur + around) + 1)]
