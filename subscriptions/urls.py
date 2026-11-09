from django.urls import path
from . import views

app_name = "subscriptions"

urlpatterns = [
    # پلن‌ها
    path("plans/", views.PlanListView.as_view(), name="plan-list"),
    path("plans/<int:pk>/", views.PlanDetailView.as_view(), name="plan-detail"),

    # خرید و مدیریت اشتراک
    path("purchase/", views.PurchaseSubscriptionView.as_view(), name="purchase"),
    path("payments/callback/<str:provider_name>/", views.PaymentCallbackView.as_view(), name="payment-callback"),
    path("payments/", views.PaymentListView.as_view(), name="payment-list"),
    path("payments/<int:pk>/", views.PaymentStatusView.as_view(), name="payment-status"),
    path("payments/<int:pk>/test-complete/", views.TestPaymentCompleteView.as_view(), name="payment-test-complete"),
    path("my/", views.MySubscriptionView.as_view(), name="my-subscription"),
    path("history/", views.MySubscriptionHistoryView.as_view(), name="subscription-history"),

    # تخفیف
    path("my-discount/", views.MyDiscountView.as_view(), name="my-discount"),

    # ادمین
    path("expire/<int:pk>/", views.ExpireSubscriptionView.as_view(), name="expire-subscription"),
    
    path("subscriptions/<int:pk>/gyms/", views.SubscriptionGymsAPIView.as_view(), name="subscription-gyms"),
    path("subscriptions/me/gyms/",views.MyActiveSubscriptionGymsAPIView.as_view(), name="my-subscription-gyms"),

]