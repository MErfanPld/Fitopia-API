from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.http import JsonResponse

from core.private_media import PrivateMediaView
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularSwaggerView,
)


def health_check(request):
    """برای Docker healthcheck و مانیتورینگ — سبک و بدون DB سنگین."""
    return JsonResponse({"status": "ok", "service": "fitopia-api"})


urlpatterns = [
    path("admin/", admin.site.urls),
    # پنل ادمین فارسی پلتفرم (is_staff / superuser)
    path("panel/sms/", include("sms_center.urls")),
    path("panel/", include("platform_admin.urls")),
    path("api/health/", health_check, name="health"),
    path("api/media/private/<path:path>", PrivateMediaView.as_view(), name="private-media"),
    path("api/accounts/", include("accounts.urls")),
    path("api/gym/", include("gym.urls")),
    path("api/core/", include("core.urls")),
    path("api/subscriptions/", include("subscriptions.urls")),
    path("api/gym-panel/", include("gym_panel.urls")),
    path("api/coach-panel/", include("coach_panel.urls")),
    path("api/my-programs/", __import__("coach_panel.student_views", fromlist=["MyProgramsView"]).MyProgramsView.as_view(), name="my-programs"),
    path("api/", include("coach_panel.public_urls")),
    path("api/tokens/", include("tokens.urls")),
    path("api/realtime/", include("realtime.urls")),
    path("api/blog/", include("blog.urls")),
    path("api/landing/", include("landing.urls")),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path(
        "api/swagger/",
        SpectacularSwaggerView.as_view(url_name="schema"),
        name="swagger-ui",
    ),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
