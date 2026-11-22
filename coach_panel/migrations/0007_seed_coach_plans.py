from django.db import migrations

PLANS = [
    # free plan is active; paid plans are created inactive — set price and activate them in admin
    dict(code="free", name="رایگان", price=0, duration_days=3650, student_limit=5, is_free=True, is_active=True, sort_order=0,
         description="شروع کار با پنل مربی",
         features=["تا ۵ شاگرد فعال", "برنامهٔ تمرینی، غذایی و مکمل", "کتابخانهٔ حرکات", "مدیریت مالی", "گفتگو با شاگردان"]),
    dict(code="pro", name="حرفه‌ای", price=0, duration_days=30, student_limit=40, is_free=False, is_active=False, sort_order=1,
         description="برای مربیان با شاگردان زیاد",
         features=["تا ۴۰ شاگرد فعال", "همهٔ امکانات پلن رایگان", "قالب و برنامهٔ عمومی", "گزارش عملکرد شاگرد"]),
    dict(code="unlimited", name="نامحدود", price=0, duration_days=30, student_limit=0, is_free=False, is_active=False, sort_order=2,
         description="بدون سقف شاگرد",
         features=["شاگرد نامحدود", "همهٔ امکانات", "اولویت در معرفی مربیان برتر"]),
]


def seed(apps, schema_editor):
    CoachPlan = apps.get_model("coach_panel", "CoachPlan")
    for p in PLANS:
        CoachPlan.objects.get_or_create(code=p["code"], defaults=p)


class Migration(migrations.Migration):
    dependencies = [("coach_panel", "0006_coach_business")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
