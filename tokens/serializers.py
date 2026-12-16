from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from subscriptions.services import (
    pick_subscription_for_token,
    total_tokens_remaining,
    union_gym_ids,
)
from .models import TOKEN_COOLDOWN_HOURS, GymToken


class GymTokenSerializer(serializers.ModelSerializer):
    qr_code = serializers.SerializerMethodField()
    gym_name = serializers.SerializerMethodField()
    gym_address = serializers.SerializerMethodField()
    is_universal = serializers.SerializerMethodField()
    seconds_remaining = serializers.IntegerField(read_only=True)

    class Meta:
        model = GymToken
        fields = [
            "id",
            "token_code",
            "gym",
            "gym_name",
            "gym_address",
            "is_universal",
            "status",
            "issued_at",
            "valid_until",
            "used_at",
            "seconds_remaining",
            "qr_code",
        ]
        read_only_fields = fields

    def get_qr_code(self, obj):
        if obj.status == "active" and obj.is_valid:
            return obj.generate_qr_base64()
        return None

    def get_gym_name(self, obj):
        return obj.gym.name if obj.gym_id else None

    def get_gym_address(self, obj):
        return obj.gym.address if obj.gym_id else None

    def get_is_universal(self, obj):
        return obj.gym_id is None


class RequestGymTokenSerializer(serializers.Serializer):
    gym_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="آیدی باشگاه؛ اگر ارسال نشود بلیت سراسری صادر می‌شود.",
    )

    def to_internal_value(self, data):
        # body خالی / gym_id خالی / رشته خالی را تحمل کن
        if data is None:
            data = {}
        if hasattr(data, "copy"):
            data = data.copy()
        else:
            data = dict(data)
        raw = data.get("gym_id", serializers.empty)
        if raw is serializers.empty or raw is None or raw == "" or raw == "null":
            data.pop("gym_id", None)
            data["gym_id"] = None
        return super().to_internal_value(data)

    def validate_gym_id(self, value):
        if value is None:
            return value
        from gym.models import Gym

        if not Gym.objects.filter(id=value).exists():
            raise serializers.ValidationError(
                {"message": "باشگاه مورد نظر یافت نشد.", "code": "gym_not_found"}
            )
        return value

    def validate(self, attrs):
        user = self.context["request"].user
        gym_id = attrs.get("gym_id")

        remaining = total_tokens_remaining(user)
        if remaining <= 0:
            raise serializers.ValidationError(
                {
                    "message": "توکن‌های اشتراک شما تمام شده است یا اشتراک فعالی ندارید.",
                    "code": "no_tokens",
                }
            )

        subscription = pick_subscription_for_token(user)
        if not subscription:
            raise serializers.ValidationError(
                {
                    "message": "اشتراک فعالی ندارید.",
                    "code": "no_subscription",
                }
            )

        cooldown_since = timezone.now() - timedelta(hours=TOKEN_COOLDOWN_HOURS)
        last_used = (
            GymToken.objects.filter(
                subscription__user=user,
                status="used",
                used_at__gte=cooldown_since,
            )
            .order_by("-used_at")
            .first()
        )
        if last_used and last_used.used_at:
            unlock_at = last_used.used_at + timedelta(hours=TOKEN_COOLDOWN_HOURS)
            seconds_left = max(int((unlock_at - timezone.now()).total_seconds()), 0)
            raise serializers.ValidationError(
                {
                    "message": (
                        f"پس از تایید توکن توسط باشگاه، تا {TOKEN_COOLDOWN_HOURS} ساعت "
                        f"امکان صدور توکن جدید ندارید."
                    ),
                    "code": "cooldown",
                    "cooldown_hours": TOKEN_COOLDOWN_HOURS,
                    "unlock_at": unlock_at.isoformat(),
                    "seconds_remaining": seconds_left,
                }
            )

        allowed_gyms = union_gym_ids(user)
        if gym_id is not None:
            if gym_id not in allowed_gyms:
                raise serializers.ValidationError(
                    {
                        "message": "این باشگاه در پلن‌های فعال شما وجود ندارد.",
                        "code": "gym_not_in_plan",
                        "gym_id": gym_id,
                        "allowed_gym_ids": sorted(allowed_gyms),
                    }
                )
        else:
            if not allowed_gyms:
                raise serializers.ValidationError(
                    {
                        "message": (
                            "پلن‌های فعال شما هیچ باشگاهی ندارند. "
                            "از پنل ادمین به پلن، باشگاه اضافه کنید."
                        ),
                        "code": "plan_has_no_gyms",
                    }
                )

        attrs["subscription"] = subscription
        return attrs


class AdmissionSportSerializer(serializers.Serializer):
    sport_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)


class ValidateGymTokenSerializer(AdmissionSportSerializer):
    token_code = serializers.CharField(
        min_length=5,
        max_length=5,
        help_text="کد ۵رقمی توکن",
    )
    gym_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="آیدی باشگاهی که اسکن در آن انجام می‌شود (برای بلیت سراسری الزامی است).",
    )

    def validate_token_code(self, value):
        value = str(value).strip()
        if not value.isdigit() or len(value) != 5:
            raise serializers.ValidationError("کد توکن باید دقیقاً ۵ رقم باشد.")
        return value
