from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin, BaseUserManager
from django.db import models
from users.utils import upload_user_avatar


class UserManager(BaseUserManager):

    def create_user(self, phone_number=None, username=None, password=None, **extra_fields):
        if not phone_number and not username:
            raise ValueError("Phone or username required")

        gender = extra_fields.get("gender")
        if not gender:
            raise ValueError("gender is required (male or female)")

        user = self.model(
            phone_number=phone_number,
            username=username,
            **extra_fields
        )

        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, phone_number=None, username=None, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        # اگر هنگام createsuperuser جنسیت داده نشد، پیش‌فرض موقت male
        extra_fields.setdefault("gender", "male")

        return self.create_user(
            phone_number=phone_number,
            username=username,
            password=password,
            **extra_fields
        )


class User(AbstractBaseUser, PermissionsMixin):
    GENDER_MALE = "male"
    GENDER_FEMALE = "female"
    GENDER_CHOICES = [
        (GENDER_MALE, "مرد"),
        (GENDER_FEMALE, "زن"),
    ]

    phone_number = models.CharField(
        max_length=15,
        unique=True,
        null=True,
        blank=True,
        verbose_name="شماره موبایل"
    )

    username = models.CharField(
        max_length=150,
        unique=True,
        null=True,
        blank=True,
        verbose_name="نام کاربری"
    )

    full_name = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="نام کامل"
    )

    gender = models.CharField(
        max_length=10,
        choices=GENDER_CHOICES,
        verbose_name="جنسیت",
        help_text="male | female — اجباری",
    )

    birth_date = models.DateField(null=True, blank=True, verbose_name="تاریخ تولد")
    avatar = models.ImageField(
        upload_to=upload_user_avatar,
        null=True,
        blank=True,
        verbose_name="آواتار"
    )

    is_active = models.BooleanField(default=True, verbose_name="فعال")
    is_staff = models.BooleanField(default=False, verbose_name="کارمند")

    is_staff_user = models.BooleanField(default=False, verbose_name="باشگاه‌دار")

    credential_version = models.PositiveIntegerField(default=0, editable=False)

    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاریخ ایجاد")

    objects = UserManager()

    USERNAME_FIELD = "phone_number"

    def __str__(self):
        if self.full_name:
            return self.full_name
        return self.phone_number or self.username or f"User-{self.id}"

    class Meta:
        verbose_name = "کاربر"
        verbose_name_plural = "کاربران"
