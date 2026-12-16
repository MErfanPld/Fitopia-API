from django.db import migrations


def populate(apps, schema_editor):
    db = schema_editor.connection.alias
    Gym = apps.get_model("gym", "Gym")
    Plan = apps.get_model("subscriptions", "Plan")
    offerings = apps.get_model("gym_panel", "GymOffering").objects.using(db)
    rights = apps.get_model("subscriptions", "PlanSport").objects.using(db)
    pairs = set(Gym.sports.through.objects.using(db).values_list("gym_id", "sport_id"))
    for gym, sport, active in offerings.values_list("gym_id", "sport_id", "is_active"):
        if active:
            pairs.add((gym, sport))
        else:
            pairs.discard((gym, sport))
    by_gym = {}
    for gym, sport in pairs:
        by_gym.setdefault(gym, []).append(sport)
    for plan, gym in Plan.gyms.through.objects.using(db).values_list("plan_id", "gym_id"):
        rights.bulk_create([
            rights.model(plan_id=plan, gym_id=gym, sport_id=sport)
            for sport in by_gym.get(gym, [])
        ], ignore_conflicts=True)


class Migration(migrations.Migration):
    dependencies = [
        ("subscriptions", "0006_plan_sports"),
        ("gym_panel", "0009_student_profile_plan_details"),
    ]
    operations = [migrations.RunPython(populate, migrations.RunPython.noop)]
