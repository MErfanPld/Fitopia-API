from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('gym', '0026_payout_evidence_schedule')]
    operations = [
        migrations.AddField(model_name='gymsportunit', name='owner_setup_pending',
                           field=models.BooleanField(default=False, editable=False, verbose_name='درخواست راه‌اندازی مالک')),
    ]
