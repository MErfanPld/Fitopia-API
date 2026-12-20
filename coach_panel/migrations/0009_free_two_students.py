from django.db import migrations, models


def reduce_free_limit(apps, schema_editor):
    CoachPlan = apps.get_model("coach_panel", "CoachPlan")
    for plan in CoachPlan.objects.filter(is_free=True, student_limit=5):
        plan.student_limit = 2
        plan.features = [
            feature.replace("۵ شاگرد", "۲ شاگرد") if isinstance(feature, str) else feature
            for feature in plan.features
        ]
        plan.save(update_fields=["student_limit", "features"])


class Migration(migrations.Migration):
    dependencies = [("coach_panel", "0008_bank_cards_requests_receipts")]

    operations = [
        migrations.AlterField(
            model_name="coachplan",
            name="student_limit",
            field=models.PositiveIntegerField(default=2, help_text="۰ یعنی نامحدود", verbose_name="سقف شاگرد فعال"),
        ),
        migrations.RunPython(reduce_free_limit, migrations.RunPython.noop),
    ]
