from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('gym_panel', '0010_weekly_settlement_prices')]

    operations = [
        migrations.CreateModel(name='GymOwnerTerms', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('body', models.TextField(verbose_name='قوانین و مقررات باشگاه‌داران')),
            ('version', models.PositiveIntegerField(default=1)),
            ('updated_at', models.DateTimeField(auto_now=True)),
        ], options={'verbose_name': 'قوانین باشگاه‌داران', 'verbose_name_plural': 'قوانین باشگاه‌داران'}),
        migrations.AddField(model_name='gymstaffaccess', name='accepted_terms_version', field=models.PositiveIntegerField(default=0)),
        migrations.AddField(model_name='gymstaffaccess', name='terms_accepted_at', field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name='gymstaffaccess', name='onboarding_password_set_at', field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name='gymstaffaccess', name='profile_completed_at', field=models.DateTimeField(blank=True, null=True)),
    ]
