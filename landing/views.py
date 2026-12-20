from django.utils import timezone
from django.db.models import Q
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from accounts.otp import normalize_phone
from .video import embed_url
from .models import GymPartnershipRequest, LandingSettings, Partner, Testimonial


def _stats(s):
    """فقط اعداد واقعی (یا مقداری که ادمین صریحاً وارد کرده). اعداد صفر برگردانده نمی‌شوند."""
    from django.contrib.auth import get_user_model
    from gym.models import Gym
    from subscriptions.models import UserSubscription
    from tokens.models import GymToken

    real = {
        "gyms": Gym.objects.public().count(),
        "users": get_user_model().objects.filter(is_active=True, is_staff=False).count(),
        "active_subscriptions": UserSubscription.objects.filter(status="active", end_date__gt=timezone.now()).count(),
        "visits": GymToken.objects.filter(status="used").count(),
    }
    over = {"gyms": s.stat_gyms, "users": s.stat_users, "active_subscriptions": s.stat_active_subscriptions, "visits": s.stat_visits}
    out = {k: (over[k] if over[k] is not None else real[k]) for k in real}
    return {k: v for k, v in out.items() if v and v > 0}


class LandingContentView(APIView):
    """محتوای عمومی لندینگ: تنظیمات، آمار واقعی، نظرات، همکاران و اشتراک‌های فعال (فقط خواندنی، بدون دادهٔ خصوصی)."""
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        from gym.models import Gym
        from subscriptions.models import Plan
        from coach_panel.models import CoachPlan

        s = LandingSettings.load()
        partners = list(Partner.objects.filter(is_active=True).values_list("name", flat=True))
        if not partners and s.show_partner_gyms_auto:
            partners = list(Gym.objects.public().order_by("-is_popular", "-popularity_score", "id").values_list("name", flat=True)[:16])
        plans = [
            {"id": p.id, "name": p.name, "description": p.description, "price": p.price,
             "token_count": p.token_count, "duration_days": p.duration_days, "gyms_count": p.gyms.count()}
            for p in Plan.objects.filter(is_active=True).prefetch_related("gyms").order_by("order", "price")
        ]
        coach_plans = list(CoachPlan.objects.filter(is_active=True).filter(Q(is_free=True) | Q(price__gt=0)).order_by("sort_order", "price").values(
            "id", "name", "description", "price", "duration_days", "student_limit", "features", "is_free"
        ))
        tutorial = None
        if s.tutorial_video:
            tutorial = {"kind": "video", "url": request.build_absolute_uri(s.tutorial_video.url)}
        elif s.tutorial_url:
            embed = embed_url(s.tutorial_url)
            tutorial = {"kind": "embed" if embed else "video", "url": embed or s.tutorial_url}
        return Response({
            "tutorial": tutorial,
            "contact": {"phone": s.contact_phone, "email": s.contact_email, "address": s.address},
            "social": {"instagram": s.instagram_url, "telegram": s.telegram_url, "x": s.x_url, "linkedin": s.linkedin_url},
            "enamad": {"url": s.enamad_url, "image": s.enamad_image_url},
            "stats": _stats(s) if s.show_stats else {},
            "testimonials": list(Testimonial.objects.filter(is_active=True).values("id", "name", "role", "text")),
            "partners": partners,
            "plans": plans,
            "coach_plans": coach_plans,
        })


class PartnershipRequestSerializer(serializers.ModelSerializer):
    gym_name = serializers.CharField(max_length=150, trim_whitespace=True, error_messages={"blank": "نام باشگاه الزامی است.", "required": "نام باشگاه الزامی است."})
    owner_name = serializers.CharField(max_length=120, trim_whitespace=True, error_messages={"blank": "نام مسئول الزامی است.", "required": "نام مسئول الزامی است."})
    phone = serializers.CharField(max_length=20, error_messages={"blank": "شماره تماس الزامی است.", "required": "شماره تماس الزامی است."})

    class Meta:
        model = GymPartnershipRequest
        fields = ("gym_name", "owner_name", "phone", "city", "address", "message")

    def validate_phone(self, value):
        try:
            return normalize_phone(value)  # 09xxxxxxxxx
        except serializers.ValidationError:
            raise serializers.ValidationError("شماره موبایل معتبر نیست (مثال: 09123456789).")


class PartnershipRequestView(APIView):
    """ثبت درخواست همکاری باشگاه از فرم لندینگ (عمومی، با محدودیت نرخ)."""
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "landing_request"

    def post(self, request):
        ser = PartnershipRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj = ser.save()
        return Response({"id": obj.id, "detail": "درخواست شما ثبت شد؛ به‌زودی با شما تماس می‌گیریم."}, status=201)
