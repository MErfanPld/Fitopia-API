from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field
from .models import *
from .sport_units import explicit_unit_mode, public_units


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


class GymDayHoursSerializer(serializers.ModelSerializer):
    """Public hours only (weekday uses the established Sun=0 code)."""

    class Meta:
        model = GymDayHours
        fields = ("id", "weekday", "gender", "is_closed", "open_time", "close_time")


class PublicSportUnitSerializer(serializers.ModelSerializer):
    sport_id = serializers.IntegerField(read_only=True)
    sport_name = serializers.CharField(source="sport.name", read_only=True)
    is_open_now = serializers.BooleanField(read_only=True)

    class Meta:
        model = GymSportUnit
        fields = ("id", "sport_id", "sport_name", "gender", "is_open_now",
                  "work_days", "open_time", "close_time", "day_overrides",
                  "session_price", "monthly_price", "quarterly_price", "yearly_price",
                  "quiet_start_1", "quiet_end_1", "quiet_start_2", "quiet_end_2", "quiet_day_windows")


class GymPublicScheduleSerializer(serializers.ModelSerializer):
    """Common effective gender hours; never reads any negotiated payout price."""
    is_peak_now = serializers.SerializerMethodField()
    sport_units = serializers.SerializerMethodField()
    explicit_unit_mode = serializers.SerializerMethodField()
    is_open_now = serializers.SerializerMethodField()
    men_is_open_now = serializers.SerializerMethodField()
    women_is_open_now = serializers.SerializerMethodField()
    men_work_days = serializers.SerializerMethodField()
    women_work_days = serializers.SerializerMethodField()
    men_open_time = serializers.SerializerMethodField()
    men_close_time = serializers.SerializerMethodField()
    women_open_time = serializers.SerializerMethodField()
    women_close_time = serializers.SerializerMethodField()

    def get_explicit_unit_mode(self, obj) -> bool:
        return explicit_unit_mode(obj)

    @extend_schema_field(PublicSportUnitSerializer(many=True))
    def get_sport_units(self, obj):
        return public_units(obj, self._at())

    @extend_schema_field(SportSerializer(many=True))
    def get_sports(self, obj):
        if explicit_unit_mode(obj):
            sports = {u.sport_id: u.sport for u in obj.sport_units.all() if u.is_active and obj.accepts_schedule_gender(u.gender)}
            return SportSerializer(list(sports.values()), many=True, context=self.context).data
        return SportSerializer(obj.sports.all(), many=True, context=self.context).data

    def _at(self):
        from django.utils import timezone
        if not hasattr(self, "_schedule_at"):
            self._schedule_at = timezone.now()
        return self._schedule_at

    def _statuses(self, obj):
        # A serializer handles multiple objects in a list; calculate each once.
        if getattr(self, "_schedule_obj", None) is not obj:
            self._schedule_obj = obj
            if explicit_unit_mode(obj):
                self._schedule_statuses = {gender: any(u.gender == gender and u.is_open_at(self._at()) for u in obj.sport_units.all())
                                           for gender in ("male", "female")}
            else:
                self._schedule_statuses = obj.open_statuses(self._at())
        return self._schedule_statuses

    def get_is_open_now(self, obj) -> bool | None:
        """Union of supported groups; null only when neither is known open."""
        values = self._statuses(obj).values()
        if True in values:
            return True
        return None if None in values else False

    def get_men_is_open_now(self, obj) -> bool | None:
        return self._statuses(obj)["male"]

    def get_women_is_open_now(self, obj) -> bool | None:
        return self._statuses(obj)["female"]

    def get_is_peak_now(self, obj) -> bool:
        if explicit_unit_mode(obj):
            return any(u.is_open_at(self._at()) and u.settlement_category(self._at()) for u in obj.sport_units.all())
        return obj.is_peak_now(self._at())

    @staticmethod
    def _days(obj, gender):
        schedule = obj.working_schedule(gender)
        if schedule is None:
            return None
        # Keep legacy comma-code representation, in Saturday-first order.
        return ",".join(sorted(schedule[0], key=lambda day: (int(day) + 1) % 7))

    @staticmethod
    def _time(obj, gender, index):
        schedule = obj.working_schedule(gender)
        if schedule is None or schedule[index] is None:
            return None
        return serializers.TimeField().to_representation(schedule[index])

    def get_men_work_days(self, obj) -> str | None:
        return self._days(obj, "male")

    def get_women_work_days(self, obj) -> str | None:
        return self._days(obj, "female")

    def get_men_open_time(self, obj) -> str | None:
        return self._time(obj, "male", 1)

    def get_men_close_time(self, obj) -> str | None:
        return self._time(obj, "male", 2)

    def get_women_open_time(self, obj) -> str | None:
        return self._time(obj, "female", 1)

    def get_women_close_time(self, obj) -> str | None:
        return self._time(obj, "female", 2)


class GymSerializer(GymPublicScheduleSerializer):
    sports = serializers.SerializerMethodField()
    facilities = GymFacilitySerializer(many=True, read_only=True)
    contact_phone = serializers.ReadOnlyField()

    class Meta:
        model = Gym
        # Explicit public allowlist: future confidential payout fields cannot leak.
        fields = (
            "id", "name", "description", "address", "phone", "phone_secondary",
            "primary_contact", "contact_phone", "sports", "facilities",
            "latitude", "longitude", "cover_image", "working_hours", "rules", "instagram",
            "telegram", "website", "whatsapp", "popularity_score", "is_popular", "gender",
            "is_open", "is_open_now", "is_peak_now", "work_days", "open_time", "close_time",
            "men_work_days", "men_open_time", "men_close_time", "men_is_open_now",
            "women_work_days", "women_open_time", "women_close_time", "women_is_open_now",
            "kind", "sport_units", "explicit_unit_mode",
        )


class GymDetailSerializer(GymPublicScheduleSerializer):
    sports = serializers.SerializerMethodField()
    facilities = GymFacilitySerializer(many=True)
    prices = serializers.SerializerMethodField()
    images = GymImageSerializer(many=True)
    videos = GymVideoSerializer(many=True)
    banners = GymBannerSerializer(many=True)
    coaches = GymCoachSerializer(many=True)
    reviews = GymReviewSerializer(many=True)
    peak_windows = serializers.SerializerMethodField()
    day_schedules = serializers.SerializerMethodField()

    average_rating = serializers.ReadOnlyField()
    google_map_url = serializers.ReadOnlyField()
    contact_phone = serializers.ReadOnlyField()

    @extend_schema_field(GymPriceSerializer(many=True))
    def get_prices(self, obj):
        return [] if explicit_unit_mode(obj) else GymPriceSerializer(obj.prices.all(), many=True, context=self.context).data

    def get_peak_windows(self, obj):
        rows = [row for row in obj.peak_windows.all() if obj.accepts_schedule_gender(row.gender)]
        return GymPeakWindowSerializer(rows, many=True).data

    def get_day_schedules(self, obj):
        rows = [row for row in obj.day_schedules.all() if obj.accepts_schedule_gender(row.gender)]
        rows.sort(key=lambda row: ((row.weekday + 1) % 7, row.gender))
        return GymDayHoursSerializer(rows, many=True).data

    class Meta:
        model = Gym
        fields = (
            "id", "name", "description", "address", "phone", "phone_secondary",
            "primary_contact", "contact_phone", "latitude", "longitude", "cover_image",
            "working_hours", "rules", "instagram", "telegram", "website", "whatsapp",
            "is_popular", "popularity_score", "gender", "is_open", "is_open_now",
            "work_days", "open_time", "close_time",
            "men_work_days", "men_open_time", "men_close_time", "men_is_open_now",
            "women_work_days", "women_open_time", "women_close_time", "women_is_open_now",
            "day_schedules", "peak_windows", "is_peak_now", "average_rating", "google_map_url",
            "sports", "facilities", "prices", "images", "videos", "banners", "coaches", "reviews", "sport_units", "explicit_unit_mode",
        )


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
