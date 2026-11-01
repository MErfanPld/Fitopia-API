from django.urls import path

from .views import (
    SportCategoryListView,
    SportListView,
    GymListView,
    GymPriceListView,
    TopPopularGymsAPIView,
    NearbyGymsAPIView,
    GymDetailAPIView,
    GymSportsAccessView,
    SportCoachesView,
)
from .customer_extra_views import SportScheduleView, GymReviewCreateView, GymReviewDetailView


urlpatterns = [
    path("categories/", SportCategoryListView.as_view()),
    path("sports/", SportListView.as_view()),
    path("", GymListView.as_view()),
    path("top/", TopPopularGymsAPIView.as_view(), name="top-gyms"),
    path("nearby/", NearbyGymsAPIView.as_view(), name="nearby-gyms"),
    path("prices/", GymPriceListView.as_view()),
    path("<int:pk>/", GymDetailAPIView.as_view(), name="gym-detail"),
    path(
        "<int:gym_id>/sports-access/",
        GymSportsAccessView.as_view(),
        name="gym-sports-access",
    ),
    path(
        "<int:gym_id>/sport/<int:sport_id>/coaches/",
        SportCoachesView.as_view(),
        name="sport-coaches",
    ),
    path(
        "<int:gym_id>/sport/<int:sport_id>/schedule/",
        SportScheduleView.as_view(),
        name="sport-schedule",
    ),
    path(
        "<int:gym_id>/reviews/<int:pk>/",
        GymReviewDetailView.as_view(),
        name="gym-review-detail",
    ),
    path(
        "<int:gym_id>/reviews/",
        GymReviewCreateView.as_view(),
        name="gym-review-create",
    ),
]
