"""Private payout records; no public file URLs or retroactive fabricated evidence."""
from django.db import models

class GymPayoutSchedule(models.Model):
    days = [(0,"دوشنبه"),(1,"سه‌شنبه"),(2,"چهارشنبه"),(3,"پنجشنبه"),(4,"جمعه"),(5,"شنبه"),(6,"یکشنبه")]
    gym = models.OneToOneField("gym.Gym",on_delete=models.CASCADE,related_name="payout_schedule")
    weekday = models.PositiveSmallIntegerField(choices=days,default=2)
    class Meta:
        constraints=[models.CheckConstraint(condition=models.Q(weekday__lte=6),name="valid_payout_weekday")]

class GymPayoutEvidence(models.Model):
    payout = models.OneToOneField("gym.GymPayout",on_delete=models.PROTECT,related_name="evidence")
    encrypted_receipt = models.BinaryField(editable=False)
    sha256 = models.CharField(max_length=64,unique=True,editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
