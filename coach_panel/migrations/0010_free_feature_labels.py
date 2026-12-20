from django.db import migrations


FREE_FEATURES = [
    "برنامهٔ تمرینی", "برنامهٔ غذایی و مکمل", "کتابخانهٔ حرکات", "مدیریت مالی",
    "گفتگو با شاگردان", "درخواست‌های مربیگری", "پروفایل عمومی مربی",
    "گزارش عملکرد شاگرد", "جلسات و برنامه زمانی", "عکس پیشرفت و رکوردها",
]


def update_free_features(apps, schema_editor):
    CoachPlan = apps.get_model("coach_panel", "CoachPlan")
    CoachPlan.objects.filter(is_free=True).update(features=FREE_FEATURES)


class Migration(migrations.Migration):
    dependencies = [("coach_panel", "0009_free_two_students")]
    operations = [migrations.RunPython(update_free_features, migrations.RunPython.noop)]
