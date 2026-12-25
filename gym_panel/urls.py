from django.urls import path, include
from .onboarding import OwnerOnboardingView
from .password_recovery import GymPasswordForgotView, GymPasswordResetView
from .views import (
    GymCoachListCreateView,
    GymCoachUpdateDeleteView,
    GymCustomerListCreateView,
    GymCustomerUpdateDeleteView,
    GymPanelLoginView,
    MyGymsView,
    GymPanelUpdateView,
    GymFieldEditRequestView,
    SuggestNewSportView,
    MyChangeRequestsView,
    GymPriceListCreateView,
    GymPriceUpdateDeleteView,
    TicketDetailView,
    TicketMessageCreateView,
)

from .sport_unit_views import GymSportUnitListView, GymSportUnitDetailView

urlpatterns = [
    path("gyms/<int:gym_id>/sport-units/", GymSportUnitListView.as_view(), name="gym-sport-units"),
    path("gyms/<int:gym_id>/sport-units/<int:unit_id>/", GymSportUnitDetailView.as_view(), name="gym-sport-unit-detail"),
    path("gyms/<int:gym_id>/onboarding/", OwnerOnboardingView.as_view(), name="gym-owner-onboarding"),
    path("auth/login/", GymPanelLoginView.as_view(), name="gym-panel-login"),
    path("auth/password/forgot/", GymPasswordForgotView.as_view(), name="gym-password-forgot"),
    path("auth/password/reset/", GymPasswordResetView.as_view(), name="gym-password-reset"),
    path("gyms/", MyGymsView.as_view(), name="gym-panel-my-gyms"),

    path("gyms/<int:gym_id>/update/", GymPanelUpdateView.as_view(), name="gym-panel-update"),
    path("gyms/<int:gym_id>/change-requests/", GymFieldEditRequestView.as_view(), name="gym-panel-field-request"),
    path("gyms/<int:gym_id>/change-requests/list/", MyChangeRequestsView.as_view(), name="gym-panel-my-requests"),
    path("gyms/<int:gym_id>/suggest-sport/", SuggestNewSportView.as_view(), name="gym-panel-suggest-sport"),
    path("gyms/<int:gym_id>/coaches/", GymCoachListCreateView.as_view(), name="gym-panel-coaches"),
    path("gyms/<int:gym_id>/coaches/<int:pk>/", GymCoachUpdateDeleteView.as_view(), name="gym-panel-coach-detail"),

    path("gyms/<int:gym_id>/tickets/<int:pk>/", TicketDetailView.as_view(), name="gym-panel-ticket-detail"),
    path("gyms/<int:gym_id>/tickets/<int:ticket_id>/messages/", TicketMessageCreateView.as_view(), name="gym-panel-ticket-message"),

    path("gyms/<int:gym_id>/customers/", GymCustomerListCreateView.as_view(), name="gym-customer-list-create"),
    path("gyms/<int:gym_id>/customers/<int:pk>/", GymCustomerUpdateDeleteView.as_view(), name="gym-customer-update-delete"),

    path("gyms/<int:gym_id>/prices/", GymPriceListCreateView.as_view(), name="gym-panel-prices"),
    path("gyms/<int:gym_id>/prices/<int:pk>/", GymPriceUpdateDeleteView.as_view(), name="gym-panel-price-detail"),
]

urlpatterns += [
    path("", include("gym_panel.management_urls")),
    path("coach/", include("gym_panel.coach_urls")),
]
