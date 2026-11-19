from rest_framework import serializers

from core.private_media import PrivateImageField
from gym.models import GymCoach
from .coach_models import (
    CoachStudent, CoachPost, TrainingProgram, TrainingExercise,
    DietProgram, DietMeal, SupplementProgram, SupplementItem, StudentMonthlyStat,
)


class CoachProfileSerializer(serializers.ModelSerializer):
    gym_name = serializers.CharField(source="gym.name", read_only=True)
    sports = serializers.PrimaryKeyRelatedField(many=True, read_only=True)

    class Meta:
        model = GymCoach
        fields = ["id", "gym", "gym_name", "full_name", "image", "specialty", "bio", "is_active", "sports"]
        read_only_fields = ["id", "gym", "gym_name", "is_active"]


class CoachProfileUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = GymCoach
        fields = ["full_name", "image", "specialty", "bio"]


class CoachStudentLinkValidationMixin:
    """gym_customer / fitopia_user باید به همان باشگاهِ مسیر مربوط باشند."""

    def _gym_id(self):
        view = self.context.get("view")
        gym_id = getattr(view, "kwargs", {}).get("gym_id") if view else None
        return int(gym_id) if gym_id is not None else None

    def validate_gym_customer(self, value):
        gym_id = self._gym_id()
        if value is not None and gym_id is not None and value.gym_id != gym_id:
            raise serializers.ValidationError("این مشتری متعلق به این باشگاه نیست.")
        return value

    def validate_fitopia_user(self, value):
        gym_id = self._gym_id()
        if value is None or gym_id is None:
            return value
        from gym_panel.models import GymCustomer
        if not GymCustomer.objects.filter(gym_id=gym_id, fitopia_user=value).exists():
            raise serializers.ValidationError(
                "این کاربر فیتوپیا مشتری این باشگاه نیست."
            )
        return value

    def validate(self, attrs):
        """
        اتصال خودکار شاگرد به حساب فیتوپیا با شمارهٔ موبایل (تا برنامه‌ها در اپ کاربر دیده شوند)؛
        فقط اگر همان شماره مشتریِ همین باشگاه با حساب فیتوپیا باشد (مثل قانون دستی بالا).
        """
        attrs = super().validate(attrs) if hasattr(super(), "validate") else attrs
        gym_id = self._gym_id()
        phone = (attrs.get("phone") or "").strip()
        already = attrs.get("fitopia_user") or getattr(self.instance, "fitopia_user_id", None)
        if gym_id is not None and phone and not already:
            from accounts.otp import normalize_phone
            from gym_panel.models import GymCustomer
            try:
                phone = normalize_phone(phone)
            except Exception:  # noqa: BLE001 — شمارهٔ نامعتبر: فقط اتصال انجام نمی‌شود
                return attrs
            cust = GymCustomer.objects.filter(gym_id=gym_id, fitopia_user__phone_number=phone).select_related("fitopia_user").first()
            if cust:
                attrs["fitopia_user"] = cust.fitopia_user
        return attrs


class CoachStudentSerializer(CoachStudentLinkValidationMixin, serializers.ModelSerializer):
    photo = PrivateImageField(required=False, allow_null=True)

    class Meta:
        model = CoachStudent
        fields = [
            "id", "coach", "gym", "gym_customer", "fitopia_user",
            "full_name", "phone", "gender", "birth_date", "photo",
            "notes", "height_cm", "weight_kg", "goal", "goal_notes", "fitness_level", "injuries", "medical_notes", "is_active", "joined_at", "created_at",
        ]
        read_only_fields = ["id", "coach", "gym", "joined_at", "created_at"]


class CoachStudentCreateSerializer(CoachStudentLinkValidationMixin, serializers.ModelSerializer):
    photo = PrivateImageField(required=False, allow_null=True)

    class Meta:
        model = CoachStudent
        fields = [
            "id", "gym_customer", "fitopia_user", "full_name", "phone",
            "gender", "birth_date", "photo", "notes", "height_cm", "weight_kg", "goal", "goal_notes", "fitness_level", "injuries", "medical_notes", "is_active",
        ]
        read_only_fields = ["id"]


class CoachPostSerializer(serializers.ModelSerializer):
    image = PrivateImageField(read_only=True)
    student_name = serializers.CharField(source="student.full_name", read_only=True, default=None)

    class Meta:
        model = CoachPost
        fields = ["id", "coach", "student", "student_name", "image", "caption", "post_type", "is_public", "created_at"]
        read_only_fields = ["id", "coach", "created_at"]


class CoachPostCreateSerializer(serializers.ModelSerializer):
    image = PrivateImageField(required=False, allow_null=True)

    def validate(self, attrs):
        if not attrs.get("image") and not (attrs.get("caption") or "").strip():
            raise serializers.ValidationError({"caption": "متن یا تصویر پست را وارد کنید."})
        return attrs

    class Meta:
        model = CoachPost
        fields = ["student", "image", "caption", "post_type", "is_public"]


class TrainingExerciseSerializer(serializers.ModelSerializer):
    exercise_image = serializers.SerializerMethodField()

    class Meta:
        model = TrainingExercise
        fields = ["id", "day_of_week", "exercise", "exercise_name", "exercise_image", "sets", "reps", "weight_kg",
                  "rest_seconds", "tempo", "notes", "order"]
        extra_kwargs = {"exercise_name": {"required": False, "allow_blank": True}}

    def get_exercise_image(self, obj):
        ex = obj.exercise
        url = (ex.images or [None])[0] if ex is not None else None
        req = self.context.get("request")
        return req.build_absolute_uri(url) if url and url.startswith("/") and req is not None else url


def _check_library_exercises(serializer, rows):
    """Plan exercises may only reference the global library or the coach's own gym exercises."""
    view = serializer.context.get("view")
    gym_id = getattr(view, "kwargs", {}).get("gym_id") if view else None
    for r in rows or []:
        ex = r.get("exercise")
        if ex is not None and ex.gym_id not in (None, gym_id):
            raise serializers.ValidationError({"exercises": "این حرکت در دسترس شما نیست."})
        if not (r.get("exercise_name") or "").strip():
            if ex is None:
                raise serializers.ValidationError({"exercises": "نام حرکت را وارد کنید یا از کتابخانه انتخاب کنید."})
            r["exercise_name"] = ex.name_fa or ex.name


class TrainingProgramSerializer(serializers.ModelSerializer):
    exercises = TrainingExerciseSerializer(many=True, read_only=True)
    student_name = serializers.CharField(source="student.full_name", read_only=True)

    class Meta:
        model = TrainingProgram
        fields = ["id", "coach", "student", "student_name", "title", "description", "year", "month", "status", "exercises", "created_at"]
        read_only_fields = ["id", "coach", "created_at"]


class TrainingProgramWriteSerializer(serializers.ModelSerializer):
    exercises = TrainingExerciseSerializer(many=True, required=False)

    class Meta:
        model = TrainingProgram
        fields = ["id", "student", "title", "description", "year", "month", "status", "exercises"]
        read_only_fields = ["id"]

    def validate(self, attrs):
        _check_library_exercises(self, attrs.get("exercises"))
        return attrs

    def create(self, validated_data):
        exercises = validated_data.pop("exercises", [])
        program = TrainingProgram.objects.create(**validated_data)
        for ex in exercises:
            TrainingExercise.objects.create(program=program, **ex)
        return program

    def update(self, instance, validated_data):
        exercises = validated_data.pop("exercises", None)
        for attr, val in validated_data.items():
            setattr(instance, attr, val)
        instance.save()
        if exercises is not None:
            instance.exercises.all().delete()
            for ex in exercises:
                TrainingExercise.objects.create(program=instance, **ex)
        return instance


class DietMealSerializer(serializers.ModelSerializer):
    class Meta:
        model = DietMeal
        fields = ["id", "meal_type", "items", "calories", "order"]


class DietProgramWriteSerializer(serializers.ModelSerializer):
    meals = DietMealSerializer(many=True, required=False)

    class Meta:
        model = DietProgram
        fields = ["id", "student", "title", "description", "year", "month", "daily_calories", "status", "meals"]
        read_only_fields = ["id"]

    def create(self, validated_data):
        meals = validated_data.pop("meals", [])
        program = DietProgram.objects.create(**validated_data)
        for meal in meals:
            DietMeal.objects.create(program=program, **meal)
        return program

    def update(self, instance, validated_data):
        meals = validated_data.pop("meals", None)
        for attr, val in validated_data.items():
            setattr(instance, attr, val)
        instance.save()
        if meals is not None:
            instance.meals.all().delete()
            for meal in meals:
                DietMeal.objects.create(program=instance, **meal)
        return instance


class DietProgramSerializer(serializers.ModelSerializer):
    meals = DietMealSerializer(many=True, read_only=True)
    student_name = serializers.CharField(source="student.full_name", read_only=True)

    class Meta:
        model = DietProgram
        fields = ["id", "coach", "student", "student_name", "title", "description", "year", "month", "daily_calories", "status", "meals", "created_at"]


class SupplementItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = SupplementItem
        fields = ["id", "name", "dosage", "timing", "notes", "order"]


class SupplementProgramWriteSerializer(serializers.ModelSerializer):
    items = SupplementItemSerializer(many=True, required=False)

    class Meta:
        model = SupplementProgram
        fields = ["id", "student", "title", "description", "year", "month", "status", "items"]
        read_only_fields = ["id"]

    def create(self, validated_data):
        items = validated_data.pop("items", [])
        program = SupplementProgram.objects.create(**validated_data)
        for item in items:
            SupplementItem.objects.create(program=program, **item)
        return program

    def update(self, instance, validated_data):
        items = validated_data.pop("items", None)
        for attr, val in validated_data.items():
            setattr(instance, attr, val)
        instance.save()
        if items is not None:
            instance.items.all().delete()
            for item in items:
                SupplementItem.objects.create(program=instance, **item)
        return instance


class SupplementProgramSerializer(serializers.ModelSerializer):
    items = SupplementItemSerializer(many=True, read_only=True)
    student_name = serializers.CharField(source="student.full_name", read_only=True)

    class Meta:
        model = SupplementProgram
        fields = ["id", "coach", "student", "student_name", "title", "description", "year", "month", "status", "items", "created_at"]


class StudentMonthlyStatSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.full_name", read_only=True)

    class Meta:
        model = StudentMonthlyStat
        fields = [
            "id", "coach", "student", "student_name", "year", "month",
            "weight_kg", "body_fat_percent", "muscle_mass_kg",
            "workouts_completed", "adherence_percent", "notes", "measurements",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "coach", "created_at", "updated_at"]
