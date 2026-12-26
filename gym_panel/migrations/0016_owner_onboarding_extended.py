from django.db import migrations, models
from django.db.models import F

def preserve_completed(apps, schema_editor):
    Access = apps.get_model('gym_panel', 'GymStaffAccess')
    # Owners who completed the original three-stage onboarding are not reopened.
    Access.objects.filter(role='owner', profile_completed_at__isnull=False).update(
        units_completed_at=F('profile_completed_at'), employees_completed_at=F('profile_completed_at'))

class Migration(migrations.Migration):
    dependencies = [('gym_panel', '0015_finance_installments'), ('gym', '0027_owner_setup_pending')]
    operations = [
        migrations.AddField(model_name='gymstaffaccess', name='units_completed_at', field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name='gymstaffaccess', name='employees_completed_at', field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name='gymstaffaccess', name='onboarding_unit_scope', field=models.BooleanField(default=False, editable=False)),
        migrations.RunPython(preserve_completed, migrations.RunPython.noop),
    ]
