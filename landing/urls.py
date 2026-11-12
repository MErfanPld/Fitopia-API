from django.urls import path

from .views import LandingContentView, PartnershipRequestView

urlpatterns = [
    path("", LandingContentView.as_view(), name="landing-content"),
    path("partnership-requests/", PartnershipRequestView.as_view(), name="landing-partnership-request"),
]
