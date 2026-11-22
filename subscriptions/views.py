from core.pagination import OptionalPageNumberPagination
from django.db import transaction
from django.utils import timezone
from django.shortcuts import get_object_or_404

from rest_framework import generics, views, status
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from rest_framework.exceptions import PermissionDenied
from rest_framework import serializers as drf_serializers
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, inline_serializer

from gym.models import Gym

from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import HttpResponseRedirect
from rest_framework.throttling import ScopedRateThrottle

from .models import Plan, UserSubscription, UserDiscountProfile, PaymentTransaction
from .payments import (
    GatewayError, PaymentUnavailable, cancel_transaction, expire_transaction, get_provider, new_expiry,
    reserve_discount, verify_and_activate,
)
from .serializers import (
    PlanSerializer,
    PlanDetailSerializer,
    UserSubscriptionSerializer,
    PurchaseSubscriptionSerializer,
    UserDiscountProfileSerializer,
    SubscriptionGymsSerializer,
    GymSerializer,
)
from .services import (
    active_subscriptions_qs,
    aggregate_subscription_payload,
    merge_purchase_into_active,
    union_gym_ids,
)


User = get_user_model()


class PlanListView(generics.ListAPIView):
    serializer_class = PlanSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        qs = Plan.objects.filter(is_active=True).prefetch_related("gyms")
        gym = self.request.query_params.get("gym")
        if gym not in (None, ""):
            if not str(gym).isdigit() or int(gym) <= 0:
                from rest_framework.exceptions import ValidationError

                raise ValidationError({"gym": "شناسهٔ باشگاه نامعتبر است."})
            qs = qs.filter(gyms__id=int(gym)).distinct()
        return qs.order_by("order", "price")


class PlanDetailView(generics.RetrieveAPIView):
    serializer_class = PlanDetailSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Plan.objects.filter(is_active=True).prefetch_related("gyms")


class PurchaseSubscriptionView(views.APIView):
    """
    خرید اشتراک — همهٔ تصمیم‌های مالی سمت سرور است:
    - قیمت از Plan.price؛ فیلدهای price/status/paid_amount کلاینت نادیده گرفته می‌شود.
    - مبلغ نهایی ۰ (پلن رایگان یا پوشش کامل با تخفیف کسب‌شده) ⇒ فعال‌سازی فوری.
    - مبلغ نهایی > ۰ ⇒ فقط با درگاه پیکربندی‌شده و پس از تایید سرور-به-سرور در
      callback فعال می‌شود؛ بدون درگاه ⇒ 503 و هیچ اشتراکی ساخته نمی‌شود.
    - هدر اختیاری Idempotency-Key (≤۶۴ نویسه) تکرار درخواست را بی‌اثر می‌کند.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=inline_serializer(
            name="PurchaseRequest",
            fields={
                "plan_id": drf_serializers.IntegerField(help_text="آیدی پلن"),
                "use_discount": drf_serializers.BooleanField(default=False),
            },
        ),
        responses={201: UserSubscriptionSerializer, 202: None},
        summary="خرید اشتراک (پلن رایگان فوری؛ پلن پولی فقط با درگاه تاییدشده)",
    )
    def post(self, request):
        serializer = PurchaseSubscriptionSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        use_discount = serializer.validated_data.get("use_discount", False)
        key = (request.headers.get("Idempotency-Key") or "").strip() or None
        if key and len(key) > 64:
            return Response({"detail": "Idempotency-Key حداکثر ۶۴ نویسه است."}, status=400)

        with transaction.atomic():
            # قفل کاربر: درخواست‌های هم‌زمان یک کاربر پشت‌سرهم اجرا می‌شوند
            User.objects.select_for_update().get(pk=request.user.pk)
            plan = get_object_or_404(
                Plan.objects.select_for_update(),
                id=serializer.validated_data["plan_id"], is_active=True,
            )

            if key:
                prior = PaymentTransaction.objects.filter(user=request.user, idempotency_key=key).first()
                if prior:
                    return self._existing(prior, plan)

            if plan.price == 0 and UserSubscription.objects.filter(user=request.user, plan=plan).exists():
                return Response(
                    {"detail": "این پلن رایگان قبلاً برای شما فعال شده است.", "code": "free_plan_already_used"},
                    status=status.HTTP_409_CONFLICT,
                )

            # تلاش پرداخت در جریانِ همین پلن → تکراری نساز
            # تراکنش‌های pending منقضی همین کاربر/پلن را ببند (تخفیف رزروشده برگردد)
            for stale in PaymentTransaction.objects.select_for_update().filter(
                user=request.user, plan=plan, status=PaymentTransaction.STATUS_PENDING,
                expires_at__lte=timezone.now(),
            ):
                expire_transaction(stale)
            pending = PaymentTransaction.objects.filter(
                user=request.user, plan=plan, status=PaymentTransaction.STATUS_PENDING,
            ).first()
            if pending and not key:
                return self._existing(pending, plan)

            discount = reserve_discount(request.user, plan) if use_discount else 0
            final_price = plan.price - discount

            if final_price == 0:
                subscription, stacked_from = merge_purchase_into_active(
                    user=request.user, plan=plan, paid_amount=plan.price - discount,
                    discount_applied=discount,
                )
                if key:
                    PaymentTransaction.objects.create(
                        user=request.user, plan=plan, amount=0, discount_amount=discount,
                        status=PaymentTransaction.STATUS_PAID, provider="none",
                        idempotency_key=key, subscription=subscription,
                        verified_at=timezone.now(),
                    )
                return Response(
                    {
                        "message": "اشتراک با موفقیت فعال شد.",
                        "subscription": UserSubscriptionSerializer(subscription).data,
                        "aggregated": aggregate_subscription_payload(request.user),
                        "stacked_with": stacked_from,
                        "discount_applied": discount,
                        "final_price": 0,
                    },
                    status=status.HTTP_201_CREATED,
                )

            # پرداخت لازم است
            try:
                provider = get_provider()
            except PaymentUnavailable:
                transaction.set_rollback(True)  # تخفیف رزروشده برگردد
                return Response(
                    {"detail": "پرداخت آنلاین در حال حاضر فعال نیست؛ اشتراکی ثبت نشد.",
                     "code": "payment_unavailable"},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )
            txn = PaymentTransaction.objects.create(
                user=request.user, plan=plan, amount=final_price, discount_amount=discount,
                provider=provider.name, idempotency_key=key, expires_at=new_expiry(),
                is_test=provider.name == "test",
            )
            callback = request.build_absolute_uri(
                f"/api/subscriptions/payments/callback/{provider.name}/"
            )
            try:
                init = provider.initiate(txn, callback)
            except GatewayError as exc:
                # درگاه جلسه نساخت: هیچ تراکنش/تخفیفی باقی نماند
                transaction.set_rollback(True)
                return Response(
                    {"detail": getattr(exc, "user_message", "") or "ارتباط با درگاه پرداخت برقرار نشد؛ بعداً تلاش کنید.", "code": "gateway_error"},
                    status=status.HTTP_502_BAD_GATEWAY,
                )
            txn.authority = init.authority
            txn.save(update_fields=["authority"])
            return Response(
                {"payment_id": txn.pk, "status": txn.status, "amount": txn.amount,
                 "redirect_url": init.redirect_url, "payment_required": True,
                 "expires_at": txn.expires_at, "is_test": txn.is_test},
                status=status.HTTP_202_ACCEPTED,
            )

    def _existing(self, txn, plan):
        body = {"payment_id": txn.pk, "status": txn.status, "amount": txn.amount, "is_test": txn.is_test}
        if txn.status == PaymentTransaction.STATUS_PAID and txn.subscription_id:
            body["subscription"] = UserSubscriptionSerializer(txn.subscription).data
            return Response(body, status=status.HTTP_200_OK)
        return Response(body, status=status.HTTP_202_ACCEPTED if txn.status == "pending" else 200)


_PAYMENT_STATE = inline_serializer(
    name="PaymentState",
    fields={
        "payment_id": drf_serializers.IntegerField(),
        "status": drf_serializers.ChoiceField(choices=["pending", "paid", "failed", "expired"]),
        "detail": drf_serializers.CharField(required=False),
    },
)


@extend_schema(
    responses={200: _PAYMENT_STATE, 202: _PAYMENT_STATE, 402: _PAYMENT_STATE, 410: _PAYMENT_STATE, 503: _PAYMENT_STATE},
    summary="بازگشت از درگاه (فقط verify سرور-به-سرور؛ Status مرورگر نادیده)",
    description="GET|POST. با PAYMENT_RESULT_REDIRECT_URL، GET به فرانت ریدایرکت می‌شود. 200 پرداخت موفق/اشتراک فعال؛ 402 ناموفق؛ 410 منقضی؛ 202/503 نتیجه نامعلوم (دوباره تلاش).",
)
class PaymentCallbackView(views.APIView):
    """
    بازگشت از درگاه. هیچ پارامتر وضعیتی از کلاینت/درگاه پذیرفته نمی‌شود؛ فقط
    authority برای پیدا کردن تراکنش استفاده می‌شود و موفقیت فقط با
    provider.verify (تماس سرور-به-سرور) و تطبیق مبلغ ثبت می‌شود.
    """

    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "payment_callback"

    def get(self, request, provider_name):
        return self._handle(request, provider_name)

    def post(self, request, provider_name):
        return self._handle(request, provider_name)

    RESULT_STATUS = {
        PaymentTransaction.STATUS_PAID: ("success", 200),
        PaymentTransaction.STATUS_FAILED: ("failed", 402),
        PaymentTransaction.STATUS_EXPIRED: ("expired", 410),
        PaymentTransaction.STATUS_CANCELLED: ("cancelled", 402),
        PaymentTransaction.STATUS_PENDING: ("pending", 202),
    }

    def _handle(self, request, provider_name):
        try:
            provider = get_provider()
        except PaymentUnavailable:
            return Response({"detail": "درگاه پرداخت فعال نیست."}, status=503)
        if provider.name != provider_name:
            return Response({"detail": "درگاه نامعتبر است."}, status=404)
        authority = provider.extract_authority(request)
        txn = PaymentTransaction.objects.filter(authority=authority, provider=provider.name).first() if authority else None
        if not txn:
            return Response({"detail": "تراکنش یافت نشد."}, status=404)
        try:
            # پارامترهای وضعیت کلاینت/مرورگر (مثل Status=OK) عمداً نادیده‌اند؛ فقط verify سرور-به-سرور
            txn = verify_and_activate(txn.pk)
        except GatewayError:
            txn.refresh_from_db()
            return self._respond(request, txn, "pending", 503, detail="تایید پرداخت با درگاه ممکن نشد؛ دوباره تلاش می‌شود.")
        label, code = self.RESULT_STATUS.get(txn.status, ("pending", 202))
        return self._respond(request, txn, label, code)

    def _respond(self, request, txn, label, code, detail=None):
        redirect_to = getattr(settings, "PAYMENT_RESULT_REDIRECT_URL", "")
        if redirect_to and request.method == "GET":
            from urllib.parse import urlencode
            sep = "&" if "?" in redirect_to else "?"
            return HttpResponseRedirect(f"{redirect_to}{sep}{urlencode({'status': label, 'payment_id': txn.pk})}")
        body = {"payment_id": txn.pk, "status": txn.status}
        if detail:
            body["detail"] = detail
        return Response(body, status=code)


@extend_schema(responses=inline_serializer(name="PaymentStatus", fields={
    "payment_id": drf_serializers.IntegerField(), "status": drf_serializers.CharField(),
    "amount": drf_serializers.IntegerField(), "subscription_id": drf_serializers.IntegerField(allow_null=True),
    "expires_at": drf_serializers.DateTimeField(allow_null=True)}), summary="وضعیت تراکنش (فقط مالک)")
def _payment_body(txn):
    return {
        "payment_id": txn.pk, "status": txn.status, "amount": txn.amount,
        "subscription_id": txn.subscription_id, "expires_at": txn.expires_at,
        "is_test": txn.is_test, "plan_id": txn.plan_id, "plan_name": txn.plan.name,
        "created_at": txn.created_at, "verified_at": txn.verified_at,
    }


class PaymentStatusView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        txn = get_object_or_404(PaymentTransaction.objects.select_related("plan"), pk=pk, user=request.user)
        return Response(_payment_body(txn))


class PaymentListView(generics.ListAPIView):
    """تاریخچهٔ تراکنش‌های خریدِ کاربر (شامل آزمایشی با is_test=true)."""
    permission_classes = [IsAuthenticated]
    pagination_class = OptionalPageNumberPagination

    def get_queryset(self):
        return PaymentTransaction.objects.filter(user=self.request.user).select_related("plan").order_by("-created_at")

    def list(self, request, *args, **kwargs):
        page = self.paginate_queryset(self.get_queryset())
        rows = [_payment_body(t) for t in (page if page is not None else self.get_queryset())]
        return self.get_paginated_response(rows) if page is not None else Response(rows)


class TestPaymentCompleteView(views.APIView):
    """
    پرداخت آزمایشی (فقط PAYMENT_MODE=test): مالک تراکنش تصمیم «approve | fail | cancel» را اعلام می‌کند؛
    خودِ بک‌اند تصمیم را ثبت و با همان مسیر verify_and_activate اشتراک را (فقط برای approve) فعال می‌کند.
    در حالت production یا بدون test mode ⇒ 404. هرگز برای تراکنش غیرآزمایشی کار نمی‌کند.
    """
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "payment_callback"

    @extend_schema(
        request=inline_serializer(name="TestPaymentAction", fields={"action": drf_serializers.ChoiceField(choices=["approve", "fail", "cancel"])}),
        summary="تکمیل پرداخت آزمایشی (فقط PAYMENT_MODE=test)",
    )
    def post(self, request, pk):
        from .payments import payment_mode

        if payment_mode() != "test":
            return Response({"detail": "یافت نشد."}, status=status.HTTP_404_NOT_FOUND)
        action = request.data.get("action")
        if action not in ("approve", "fail", "cancel"):
            return Response({"detail": "action باید approve، fail یا cancel باشد."}, status=400)
        with transaction.atomic():
            txn = get_object_or_404(
                PaymentTransaction.objects.select_for_update(of=("self",)).select_related("plan", "user"),
                pk=pk, user=request.user, is_test=True,
            )
            if txn.status == PaymentTransaction.STATUS_PENDING and not txn.is_expired:
                if action == "cancel":
                    txn.test_decision = "cancelled"
                    txn.save(update_fields=["test_decision"])
                    cancel_transaction(txn)
                elif action == "fail":
                    txn.test_decision = "failed"
                    txn.save(update_fields=["test_decision"])
                else:
                    txn.test_decision = "approved"
                    txn.save(update_fields=["test_decision"])
        if action in ("approve", "fail"):
            try:
                txn = verify_and_activate(pk)
            except GatewayError:
                return Response({"detail": "تایید ممکن نشد."}, status=503)
        else:
            txn = PaymentTransaction.objects.select_related("plan").get(pk=pk)
        return Response(_payment_body(txn))


class MySubscriptionView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        aggregated = aggregate_subscription_payload(request.user)
        if not aggregated:
            return Response(
                {"message": "اشتراک فعالی ندارید."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(aggregated)


class MySubscriptionHistoryView(generics.ListAPIView):
    pagination_class = OptionalPageNumberPagination
    serializer_class = UserSubscriptionSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return (
            UserSubscription.objects.filter(user=self.request.user)
            .select_related("plan")
            .order_by("-created_at")
        )


class MyDiscountView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            profile = request.user.discount_profile
            return Response(UserDiscountProfileSerializer(profile).data)
        except UserDiscountProfile.DoesNotExist:
            return Response(
                {
                    "accumulated_leftover_tokens": 0,
                    "discount_amount": 0,
                    "is_used": False,
                }
            )


class ExpireSubscriptionView(views.APIView):
    permission_classes = [IsAdminUser]

    def post(self, request, pk):
        subscription = get_object_or_404(UserSubscription, pk=pk)
        subscription.expire()
        return Response(
            {"message": "اشتراک منقضی شد و توکن‌های باقیمانده ذخیره شدند."}
        )


class SubscriptionGymsAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        subscription = get_object_or_404(
            UserSubscription.objects.select_related("plan").prefetch_related(
                "plan__gyms"
            ),
            pk=pk,
        )
        if subscription.user_id != request.user.id and not request.user.is_staff:
            raise PermissionDenied("شما به این اشتراک دسترسی ندارید.")
        return Response(SubscriptionGymsSerializer(subscription).data)


class MyActiveSubscriptionGymsAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        actives = list(active_subscriptions_qs(request.user))
        if not actives:
            return Response(
                {"detail": "اشتراک فعالی یافت نشد."},
                status=status.HTTP_404_NOT_FOUND,
            )
        gym_ids = union_gym_ids(request.user)
        gyms = Gym.objects.public().filter(id__in=gym_ids)
        primary = actives[0]
        return Response(
            {
                "subscription_id": primary.id,
                "active_subscription_ids": [s.id for s in actives],
                "plan_name": (
                    primary.plan.name
                    if len(actives) == 1
                    else "چند پلن (تجمیع‌شده)"
                ),
                "status": "active",
                "is_active": True,
                "gyms": GymSerializer(gyms, many=True).data,
            }
        )
