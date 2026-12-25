from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("gym_panel", "0011_owner_onboarding")]
    operations = [
        migrations.AddField(
            model_name="gymstaffaccess", name="use_role_defaults",
            field=models.BooleanField(default=True),
        ),
    ]
