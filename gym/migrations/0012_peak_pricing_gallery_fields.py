from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("gym", "0011_gym_phone_secondary_primary_contact"),
    ]

    operations = [
        migrations.AddField(
            model_name="gym",
            name="agreed_visit_price",
            field=models.PositiveIntegerField(
                default=0,
                help_text="مبلغ پایه توافق‌شده با باشگاه؛ در peak = ۱۰۰٪، در off-peak = درصد مشخص",
                verbose_name="قیمت توافقی هر ورود (تومان)",
            ),
        ),
        migrations.AddField(
            model_name="gym",
            name="off_peak_percent",
            field=models.PositiveSmallIntegerField(
                default=70,
                help_text="مثلاً ۷۰ یعنی در ساعات غیرشلوغ ۷۰٪ قیمت توافقی پرداخت می‌شود",
                verbose_name="درصد قیمت زمان خلوت (off-peak)",
            ),
        ),
        migrations.CreateModel(
            name="GymPeakWindow",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "weekday",
                    models.PositiveSmallIntegerField(
                        blank=True,
                        choices=[
                            (0, "دوشنبه"),
                            (1, "سه‌شنبه"),
                            (2, "چهارشنبه"),
                            (3, "پنجشنبه"),
                            (4, "جمعه"),
                            (5, "شنبه"),
                            (6, "یکشنبه"),
                        ],
                        help_text="خالی = همه روزها",
                        null=True,
                        verbose_name="روز هفته",
                    ),
                ),
                ("start_time", models.TimeField(verbose_name="از ساعت")),
                ("end_time", models.TimeField(verbose_name="تا ساعت")),
                ("label", models.CharField(blank=True, default="", max_length=100, verbose_name="برچسب")),
                (
                    "gym",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="peak_windows",
                        to="gym.gym",
                        verbose_name="باشگاه",
                    ),
                ),
            ],
            options={
                "verbose_name": "بازه شلوغی",
                "verbose_name_plural": "بازه‌های شلوغی باشگاه",
                "ordering": ["weekday", "start_time"],
            },
        ),
    ]
