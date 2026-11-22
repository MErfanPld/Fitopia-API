from rest_framework import serializers

from core.private_media import PrivateImageField
from .models import (
    CoachFee, CoachPayment, CoachAppointment,
    Exercise, WorkoutSession, WorkoutSet, PersonalRecord,
    ProgressPhoto, FeedLike, FeedComment, BodyMeasurement, WorkoutTemplate, WorkoutTemplateExercise,
)


LIBRARY_FIELDS = [
    "name_en", "name_fa", "description", "primary_muscle", "target_muscles", "secondary_muscles", "equipment_key",
    "category", "training_types", "level", "mechanic", "force", "steps", "images", "tags",
    "sets_hint", "reps_hint", "rest_hint", "source",
]


def abs_media(request, url):
    """Library images may be stored locally (/media/…); give clients an absolute URL."""
    if url and url.startswith("/") and request is not None:
        return request.build_absolute_uri(url)
    return url


class ExerciseSerializer(serializers.ModelSerializer):
    is_favorite = serializers.SerializerMethodField()

    def to_representation(self, obj):
        data = super().to_representation(obj)
        req = self.context.get("request")
        data["images"] = [abs_media(req, u) for u in data.get("images") or []]
        return data
    is_library = serializers.SerializerMethodField()

    class Meta:
        model = Exercise
        fields = [
            "id", "gym", "coach", "name", "muscle_group", "equipment",
            "instructions", "video_url", "is_public", "created_at", *LIBRARY_FIELDS, "is_favorite", "is_library",
        ]
        read_only_fields = ["id", "gym", "coach", "created_at", "source", "is_favorite", "is_library"]

    def get_is_favorite(self, obj):
        favs = self.context.get("favorite_ids")
        return obj.id in favs if favs is not None else False

    def get_is_library(self, obj):
        return obj.gym_id is None

    def validate_name(self, v):
        if not v.strip():
            raise serializers.ValidationError("نام حرکت را وارد کنید.")
        return v.strip()

    def validate_images(self, v):
        if not isinstance(v, list) or not all(isinstance(x, str) and x.startswith(("https://", "/media/")) for x in v):
            raise serializers.ValidationError("آدرس تصویر نامعتبر است.")
        return v[:6]


class BodyMeasurementSerializer(serializers.ModelSerializer):
    class Meta:
        model = BodyMeasurement
        fields = ["id", "student", "measured_at", "weight_kg", "body_fat_percent", "muscle_mass_kg", "chest_cm",
                  "waist_cm", "hip_cm", "arm_cm", "thigh_cm", "notes", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate(self, attrs):
        limits = {"weight_kg": (20, 350), "body_fat_percent": (2, 70), "muscle_mass_kg": (5, 200)}
        for f, (lo, hi) in limits.items():
            v = attrs.get(f)
            if v is not None and not lo <= float(v) <= hi:
                raise serializers.ValidationError({f: f"مقدار باید بین {lo} و {hi} باشد."})
        measured = [f for f in ("weight_kg", "body_fat_percent", "muscle_mass_kg", "chest_cm", "waist_cm", "hip_cm", "arm_cm", "thigh_cm")
                    if attrs.get(f) is not None]
        if not measured and not self.instance:
            raise serializers.ValidationError({"weight_kg": "حداقل یک اندازه را وارد کنید."})
        return attrs


class WorkoutTemplateExerciseSerializer(serializers.ModelSerializer):
    class Meta:
        model = WorkoutTemplateExercise
        fields = ["id", "day_of_week", "exercise", "exercise_name", "sets", "reps", "weight_kg", "rest_seconds", "tempo", "notes", "order"]
        extra_kwargs = {"exercise_name": {"required": False, "allow_blank": True}}


class WorkoutTemplateSerializer(serializers.ModelSerializer):
    exercises = WorkoutTemplateExerciseSerializer(many=True, required=False)

    class Meta:
        model = WorkoutTemplate
        fields = ["id", "title", "description", "is_public", "level", "goal", "duration_weeks", "exercises", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs):
        from gym_panel.coach_serializers import _check_library_exercises
        _check_library_exercises(self, attrs.get("exercises"))
        return attrs

    def _write_rows(self, tpl, rows):
        tpl.exercises.all().delete()
        WorkoutTemplateExercise.objects.bulk_create([WorkoutTemplateExercise(template=tpl, **r) for r in rows])

    def create(self, validated_data):
        rows = validated_data.pop("exercises", [])
        tpl = WorkoutTemplate.objects.create(**validated_data)
        self._write_rows(tpl, rows)
        return tpl

    def update(self, instance, validated_data):
        rows = validated_data.pop("exercises", None)
        for k, v in validated_data.items():
            setattr(instance, k, v)
        instance.save()
        if rows is not None:
            self._write_rows(instance, rows)
        return instance


class WorkoutSetSerializer(serializers.ModelSerializer):
    exercise_name = serializers.CharField(source="exercise.name", read_only=True)

    class Meta:
        model = WorkoutSet
        fields = [
            "id", "exercise", "exercise_name", "set_number", "reps",
            "weight_kg", "duration_seconds", "rpe", "notes", "order",
        ]


class WorkoutSessionSerializer(serializers.ModelSerializer):
    sets = WorkoutSetSerializer(many=True, required=False)
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    total_volume = serializers.SerializerMethodField()

    class Meta:
        model = WorkoutSession
        fields = [
            "id", "coach", "student", "student_name", "gym", "title",
            "performed_at", "duration_minutes", "notes", "feeling",
            "sets", "total_volume", "created_at",
        ]
        read_only_fields = ["id", "coach", "gym", "created_at"]

    def get_total_volume(self, obj):
        total = 0
        for s in obj.sets.all():
            if s.weight_kg and s.reps:
                total += float(s.weight_kg) * s.reps
        return round(total, 2)


class WorkoutSessionWriteSerializer(serializers.ModelSerializer):
    sets = WorkoutSetSerializer(many=True, required=False)

    class Meta:
        model = WorkoutSession
        fields = [
            "id", "student", "title", "performed_at", "duration_minutes",
            "notes", "feeling", "sets",
        ]
        read_only_fields = ["id"]

    def create(self, validated_data):
        sets_data = validated_data.pop("sets", [])
        session = WorkoutSession.objects.create(**validated_data)
        for i, s in enumerate(sets_data):
            data = dict(s)
            data.setdefault("order", i)
            WorkoutSet.objects.create(session=session, **data)
        return session

    def update(self, instance, validated_data):
        sets_data = validated_data.pop("sets", None)
        for attr, val in validated_data.items():
            setattr(instance, attr, val)
        instance.save()
        if sets_data is not None:
            instance.sets.all().delete()
            for i, s in enumerate(sets_data):
                data = dict(s)
                data.setdefault("order", i)
                WorkoutSet.objects.create(session=instance, **data)
        return instance


class PersonalRecordSerializer(serializers.ModelSerializer):
    exercise_name = serializers.CharField(source="exercise.name", read_only=True)
    student_name = serializers.CharField(source="student.full_name", read_only=True)

    class Meta:
        model = PersonalRecord
        fields = [
            "id", "coach", "student", "student_name", "gym", "exercise",
            "exercise_name", "value", "unit", "achieved_at", "notes",
            "workout_set", "created_at",
        ]
        read_only_fields = ["id", "coach", "gym", "created_at"]


class ProgressPhotoSerializer(serializers.ModelSerializer):
    image = PrivateImageField()
    student_name = serializers.CharField(source="student.full_name", read_only=True)

    class Meta:
        model = ProgressPhoto
        fields = [
            "id", "coach", "student", "student_name", "gym", "image",
            "caption", "side", "taken_at", "weight_kg", "created_at",
        ]
        read_only_fields = ["id", "coach", "gym", "created_at"]


class FeedCommentSerializer(serializers.ModelSerializer):
    user_name = serializers.SerializerMethodField()

    class Meta:
        model = FeedComment
        fields = ["id", "post", "user", "user_name", "text", "created_at", "is_mine"]
        read_only_fields = ["id", "post", "user", "created_at", "is_mine"]

    is_mine = serializers.SerializerMethodField()

    def get_is_mine(self, obj):
        req = self.context.get("request")
        return bool(req and obj.user_id == req.user.id)

    def validate_text(self, v):
        v = (v or "").strip()
        if not v:
            raise serializers.ValidationError("متن نظر را وارد کنید.")
        return v[:1000]

    def get_user_name(self, obj):
        u = obj.user
        return getattr(u, "full_name", None) or getattr(u, "username", None) or str(u.id)


class CoachFeeSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    paid = serializers.SerializerMethodField()

    class Meta:
        model = CoachFee
        fields = ["id", "student", "student_name", "title", "amount", "due_date", "note", "paid", "created_at"]
        read_only_fields = ["id", "created_at"]

    def get_paid(self, obj):
        return sum(p.amount for p in obj.payments.all())

    def validate_amount(self, v):
        if v <= 0:
            raise serializers.ValidationError("مبلغ باید بیشتر از صفر باشد.")
        return v


class CoachPaymentSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    fee_title = serializers.CharField(source="fee.title", read_only=True, default=None)

    class Meta:
        model = CoachPayment
        fields = ["id", "student", "student_name", "fee", "fee_title", "amount", "paid_at", "method", "note", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_amount(self, v):
        if v <= 0:
            raise serializers.ValidationError("مبلغ باید بیشتر از صفر باشد.")
        return v

    def validate(self, attrs):
        fee, student = attrs.get("fee"), attrs.get("student") or getattr(self.instance, "student", None)
        if fee is not None and student is not None and fee.student_id != student.id:
            raise serializers.ValidationError({"fee": "این بدهی متعلق به شاگرد انتخاب‌شده نیست."})
        return attrs


class CoachAppointmentSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.full_name", read_only=True)

    class Meta:
        model = CoachAppointment
        fields = ["id", "student", "student_name", "starts_at", "duration_min", "title", "done", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_duration_min(self, v):
        if not 5 <= v <= 600:
            raise serializers.ValidationError("مدت جلسه باید بین ۵ تا ۶۰۰ دقیقه باشد.")
        return v
