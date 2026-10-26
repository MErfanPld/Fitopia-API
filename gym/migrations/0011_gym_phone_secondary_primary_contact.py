from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("gym", "0010_gymcoach_user_is_active"),
    ]

    operations = [
        migrations.AddField(
            model_name="gym",
            name="phone_secondary",
            field=models.CharField(
                blank=True,
                default="",
                help_text="اختیاری — شماره دوم باشگاه",
                max_length=20,
                verbose_name="شماره تماس ۲",
            ),
        ),
        migrations.AddField(
            model_name="gym",
            name="primary_contact",
            field=models.CharField(
                choices=[
                    ("phone", "شماره تماس ۱ (اصلی)"),
                    ("phone_secondary", "شماره تماس ۲"),
                ],
                default="phone",
                help_text="کدام شماره هنگام تماس/فراخوانی استفاده شود",
                max_length=20,
                verbose_name="شماره پیش‌فرض تماس",
            ),
        ),
        migrations.AlterField(
            model_name="gym",
            name="phone",
            field=models.CharField(max_length=20, verbose_name="شماره تماس ۱"),
        ),
    ]
