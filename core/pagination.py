from rest_framework.pagination import PageNumberPagination


class OptionalPageNumberPagination(PageNumberPagination):
    """
    صفحه‌بندی opt-in (سازگار با کلاینت‌های فعلی):
    - بدون پارامتر `page`/`page_size` ⇒ همان آرایهٔ ساده‌ی قبلی (بدون تغییر).
    - با `?page=N` (و اختیاری `page_size`≤۱۰۰) ⇒ {count, next, previous, results}.
    page نامعتبر ⇒ ۴۰۴ استاندارد DRF.
    """

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100

    def paginate_queryset(self, queryset, request, view=None):
        if "page" not in request.query_params and "page_size" not in request.query_params:
            return None
        return super().paginate_queryset(queryset, request, view)
