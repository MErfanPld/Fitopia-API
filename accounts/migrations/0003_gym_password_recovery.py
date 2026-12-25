from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0002_support_ticket")]
    operations = [
        migrations.AlterField(model_name="phoneotp", name="purpose", field=models.CharField(
            max_length=20, choices=[("register", "ثبت‌نام"), ("login", "ورود"),
              ("reset_password", "فراموشی رمز"), ("gym_reset_password", "فراموشی رمز پنل باشگاه")])),
    ]
