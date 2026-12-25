from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("users", "0004_require_user_gender")]
    operations = [
        migrations.AddField(model_name="user", name="credential_version",
                            field=models.PositiveIntegerField(default=0, editable=False)),
    ]
