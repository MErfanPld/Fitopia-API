from rest_framework import serializers
from .models import *


class SportCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = SportCategory
        fields = "__all__"


class SportSerializer(serializers.ModelSerializer):
    class Meta:
        model = Sport
        fields = "__all__"


class GymFacilitySerializer(serializers.ModelSerializer):
    class Meta:
        model = GymFacility
        fields = "__all__"


class GymPeakWindowSerializer(serializers.ModelSerializer):
    class Meta:
        model = GymPeakWindow
        fields = ("id", "weekday", "gender", "slot", "start_time", "end_time", "label")


class GymPriceSerializer(serializers.ModelSerializer):
    sport = SportSerializer(read_only=True)

    class Meta:
        model = GymPrice
        fields = "__all__"


class GymImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = GymImage
        fields = "__all__"


class GymVideoSerializer(serializers.ModelSerializer):
    class Meta:
        model = GymVideo
        fields = "__all__"


class GymBannerSerializer(serializers.ModelSerializer):
    class Meta:
        model = GymBanner
        fields = "__all__"


class GymCoachSerializer(serializers.ModelSerializer):
    """نمایش عمومی مربی؛ شناسهٔ حساب کاربری (user) عمداً حذف شده است."""

    class Meta:
        model = GymCoach
        exclude = ("user",)


class GymReviewSerializer(serializers.ModelSerializer):
    """نظر عمومی؛ شناسهٔ کاربر عمداً منتشر نمی‌شود."""

    class Meta:
        model = GymReview
        exclude = ("user",)


class GymSerializer(serializers.ModelSerializer):
    sports = SportSerializer(many=True, read_only=True)
    facilities = GymFacilitySerializer(many=True, read_only=True)
    contact_phone = serializers.ReadOnlyField()
    is_peak_now = serializers.SerializerMethodField()
    is_open_now = serializers.SerializerMethodField()

    def get_is_open_now(self, obj):
        """true/false از روی ساعات کاری و کلید دستی؛ null وقتی ساعات کاری نامشخص است."""
        return obj.is_open_now()

    class Meta:
        model = Gym
        # شرایط تسویهٔ پلتفرم با باشگاه محرمانه است و در API عمومی نمی‌آید
        exclude = ("agreed_visit_price", "off_peak_percent", "off_peak_price", "men_visit_price", "women_visit_price", "men_off_peak_price", "women_off_peak_price", "men_off_peak_price_2", "women_off_peak_price_2")

    def get_is_peak_now(self, obj):
        return obj.is_peak_now()


class GymDetailSerializer(serializers.ModelSerializer):

    sports = SportSerializer(many=True)

    facilities = GymFacilitySerializer(many=True)

    prices = GymPriceSerializer(many=True)

    images = GymImageSerializer(many=True)

    videos = GymVideoSerializer(many=True)

    banners = GymBannerSerializer(many=True)

    coaches = GymCoachSerializer(many=True)

    reviews = GymReviewSerializer(many=True)

    peak_windows = GymPeakWindowSerializer(many=True)

    average_rating = serializers.ReadOnlyField()

    google_map_url = serializers.ReadOnlyField()

    contact_phone = serializers.ReadOnlyField()

    is_peak_now = serializers.SerializerMethodField()
    is_open_now = serializers.SerializerMethodField()

    def get_is_open_now(self, obj):
        return obj.is_open_now()

    class Meta:
        model = Gym

        fields = (
            "id",
            "name",
            "description",
            "address",
            "phone",
            "phone_secondary",
            "primary_contact",
            "contact_phone",
            "latitude",
            "longitude",
            "cover_image",
            "working_hours",
            "rules",
            "instagram",
            "telegram",
            "website",
            "whatsapp",
            "is_popular",
            "popularity_score",
            "gender",
            "is_open",
            "is_open_now",
            "work_days",
            "open_time",
            "close_time",
            "peak_windows",
            "is_peak_now",
            "average_rating",
            "google_map_url",
            "sports",
            "facilities",
            "prices",
            "images",
            "videos",
            "banners",
            "coaches",
            "reviews",
        )

    def get_is_peak_now(self, obj):
        return obj.is_peak_now()


class SportAccessSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    has_access = serializers.BooleanField()

class GymSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Gym
        fields = ('id','name')

class CoachSerializer(serializers.ModelSerializer):
    class Meta:
        model = GymCoach
        fields = ('id','full_name','image','specialty','bio')


class GymReviewCreateSerializer(serializers.ModelSerializer):
    comment = serializers.CharField(max_length=1000, trim_whitespace=True)

    class Meta:
        model = GymReview
        fields = ("rating", "comment")

    def validate_rating(self, value):
        if value < 1 or value > 5:
            raise serializers.ValidationError("امتیاز باید بین ۱ تا ۵ باشد.")
        return value
