from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("gym_panel", "0012_staff_permission_defaults")]
    operations = [
        migrations.AddField(
            model_name="gymvisit",
            name="settlement_gender",
            field=models.CharField(
                max_length=7, choices=[("male", "آقایان"), ("female", "بانوان"), ("unknown", "نامشخص")],
                default="unknown", editable=False, verbose_name="گروه تسویه در زمان ورود",
            ),
        ),
    ]
