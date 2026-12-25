from django import forms
from django.db import transaction

from gym.models import Gym
from .models import Plan, PlanSport
from gym.sport_units import explicit_unit_mode


class PlanAccessForm(forms.ModelForm):
    access = forms.MultipleChoiceField(
        label="رشته‌های مجاز به تفکیک باشگاه",
        widget=forms.CheckboxSelectMultiple,
        help_text="فقط رشته‌های انتخاب‌شده قابل پذیرش هستند. باشگاه بدون رشته فعال در فهرست نیست.",
    )

    class Meta:
        model = Plan
        exclude = ("gyms",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        groups = []
        for gym in Gym.objects.prefetch_related("sports", "offerings__sport", "sport_units__sport").order_by("name", "pk"):
            if explicit_unit_mode(gym):
                sports = {unit.sport_id: unit.sport.name for unit in gym.sport_units.all()
                          if unit.is_active and gym.accepts_schedule_gender(unit.gender)}
            else:
                sports = {s.pk: s.name for s in gym.sports.all()}
                for offering in gym.offerings.all():
                    if offering.is_active:
                        sports[offering.sport_id] = offering.sport.name
                    else:
                        sports.pop(offering.sport_id, None)
                # Prepare rights to new draft-unit sports without making those
                # sports admissible until the explicit activation.
                for unit in gym.sport_units.all():
                    if unit.is_active and gym.accepts_schedule_gender(unit.gender) and unit.sport_id not in sports:
                        sports[unit.sport_id] = f"{unit.sport.name} (بخش در حال آماده‌سازی)"
            if sports:
                groups.append((f"{gym.name} (#{gym.pk})", [
                    (f"{gym.pk}:{pk}", name) for pk, name in sorted(sports.items(), key=lambda row: row[1])
                ]))
        self.fields["access"].choices = groups
        if self.instance.pk:
            self.initial["access"] = [
                f"{gym}:{sport}" for gym, sport in self.instance.sport_access.values_list("gym_id", "sport_id")
            ]

    @transaction.atomic
    def _save_m2m(self):
        super()._save_m2m()
        plan = Plan.objects.select_for_update().get(pk=self.instance.pk)
        pairs = {tuple(map(int, key.split(":"))) for key in self.cleaned_data["access"]}
        plan.gyms.set({gym for gym, _ in pairs})
        plan.sport_access.all().delete()
        PlanSport.objects.bulk_create([
            PlanSport(plan=plan, gym_id=gym, sport_id=sport) for gym, sport in pairs
        ])
