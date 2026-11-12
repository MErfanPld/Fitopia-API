from django.urls import path
from .views import (
    RegisterView,
    LoginView,
    LogoutView,
    UserProfileAPIView,
    ChangePasswordView,
    OTPSendView,
    TokenRefreshThrottledView,
    OTPLoginView,
    PasswordForgotView,
    PasswordResetView,
    SupportTicketListCreateView,
)

urlpatterns = [
    path("register/", RegisterView.as_view()),
    path("login/", LoginView.as_view()),
    path("otp/send/", OTPSendView.as_view(), name="otp-send"),
    path("token/refresh/", TokenRefreshThrottledView.as_view(), name="token-refresh"),
    path("login/otp/", OTPLoginView.as_view(), name="login-otp"),
    path("password/forgot/", PasswordForgotView.as_view(), name="password-forgot"),
    path("password/reset/", PasswordResetView.as_view(), name="password-reset"),
    path("logout/", LogoutView.as_view()),
    path("profile/", UserProfileAPIView.as_view(), name="user-profile"),
    path("support-tickets/", SupportTicketListCreateView.as_view(), name="support-tickets"),
    path("change-password/", ChangePasswordView.as_view(), name="change-password"),
]
