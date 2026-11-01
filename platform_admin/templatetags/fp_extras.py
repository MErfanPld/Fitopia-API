from django import template

register = template.Library()


@register.filter
def money(value):
    """۲۵۰۰۰۰۰ → 2,500,000 (جداکنندهٔ هزارگان؛ locale فارسی گروه‌بندی ندارد)."""
    try:
        return f"{int(round(float(value))):,}"
    except (TypeError, ValueError):
        return value
