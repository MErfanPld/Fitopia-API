from django.db.models import Q

from gym.models import Sport
from gym_panel.models import GymOffering
from .models import PlanSport


def admission_sports(gym_id):
    offerings = GymOffering.objects.filter(gym_id=gym_id)
    return Sport.objects.filter(
        Q(gyms=gym_id) | Q(pk__in=offerings.filter(is_active=True).values("sport_id"))
    ).exclude(pk__in=offerings.filter(is_active=False).values("sport_id")).distinct().order_by("name", "pk")


def plan_allows(plan_id, gym_id, sport_id):
    return PlanSport.objects.filter(
        plan_id=plan_id, plan__gyms=gym_id, gym_id=gym_id, sport_id=sport_id,
        sport__in=admission_sports(gym_id),
    ).exists()
