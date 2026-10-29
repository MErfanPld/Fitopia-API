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

from .models import Plan, UserSubscription, UserDiscountProfile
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


class PlanListView(generics.ListAPIView):
    serializer_class = PlanSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Plan.objects.filter(is_active=True).prefetch_related("gyms")


class PlanDetailView(generics.RetrieveAPIView):
    serializer_class = PlanDetailSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Plan.objects.filter(is_active=True).prefetch_related("gyms")


class PurchaseSubscriptionView(views.APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=inline_serializer(
            name="PurchaseRequest",
            fields={
                "plan_id": drf_serializers.IntegerField(help_text="آیدی پلن"),
                "use_discount": drf_serializers.BooleanField(
                    default=False, help_text="استفاده از تخفیف"
                ),
            },
        ),
        responses={201: UserSubscriptionSerializer},
        summary="خرید اشتراک (تلفیق با اشتراک فعال قبلی؛ قبلی cancel نمی‌شود)",
    )
    def post(self, request):
        serializer = PurchaseSubscriptionSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)

        plan = get_object_or_404(
            Plan,
            id=serializer.validated_data["plan_id"],
            is_active=True,
        )
        use_discount = serializer.validated_data.get("use_discount", False)

        with transaction.atomic():
            # دیگر اشتراک فعال قبلی cancel نمی‌شود — با هم stack می‌شوند
            discount_amount = 0
            discount_profile = None
            if use_discount:
                try:
                    discount_profile = (
                        UserDiscountProfile.objects.select_for_update()
                        .get(user=request.user)
                    )
                    if (
                        discount_profile.discount_amount > 0
                        and not discount_profile.is_used
                    ):
                        discount_amount = min(
                            discount_profile.discount_amount, plan.price
                        )
                except UserDiscountProfile.DoesNotExist:
                    discount_profile = None

            final_price = plan.price - discount_amount

            subscription, stacked_from = merge_purchase_into_active(
                user=request.user,
                plan=plan,
                paid_amount=final_price,
                discount_applied=discount_amount,
            )

            if discount_amount > 0 and discount_profile is not None:
                discount_profile.use_discount()

        aggregated = aggregate_subscription_payload(request.user)

        return Response(
            {
                "message": (
                    "اشتراک خریداری شد و با اشتراک‌های فعال قبلی تلفیق شد."
                    if stacked_from
                    else "اشتراک با موفقیت خریداری شد."
                ),
                "subscription": UserSubscriptionSerializer(subscription).data,
                "aggregated": aggregated,
                "stacked_with": stacked_from,
                "discount_applied": discount_amount,
                "final_price": final_price,
            },
            status=status.HTTP_201_CREATED,
        )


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
        gyms = Gym.objects.filter(id__in=gym_ids)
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
