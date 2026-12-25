from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("gym", "0022_gender_work_days_closed_override")]
    operations = [
        migrations.AddField(
            model_name="gymweeklysettlement", name="gender_breakdown",
            field=models.JSONField(null=True, blank=True, editable=False),
        ),
        migrations.AddField(
            model_name="gymweeklysettlement", name="sport_breakdown",
            field=models.JSONField(null=True, blank=True, editable=False),
        ),
    ]
