# Generated manually for required gender field

from django.db import migrations, models


def fill_empty_gender(apps, schema_editor):
    User = apps.get_model("users", "User")
    # رکوردهای خالی/نامعتبر را پر می‌کنیم تا NOT NULL و choices برقرار شوند
    User.objects.filter(models.Q(gender__isnull=True) | models.Q(gender="")).update(
        gender="male"
    )
    User.objects.exclude(gender__in=["male", "female"]).update(gender="male")


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0003_user_avatar_user_birth_date_user_gender"),
    ]

    operations = [
        migrations.RunPython(fill_empty_gender, noop_reverse),
        migrations.AlterField(
            model_name="user",
            name="gender",
            field=models.CharField(
                choices=[("male", "مرد"), ("female", "زن")],
                help_text="male | female — اجباری",
                max_length=10,
                verbose_name="جنسیت",
            ),
        ),
    ]
