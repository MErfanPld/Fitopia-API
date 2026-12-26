"""Named gym-specific permission templates; grants remain explicit snapshots."""
from django.db import models

class GymPermissionTeam(models.Model):
    gym = models.ForeignKey("gym.Gym", on_delete=models.CASCADE, related_name="permission_teams")
    name = models.CharField(max_length=100)
    name_key = models.CharField(max_length=150, editable=False)
    codes = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "gym_panel"
        verbose_name = "گروه مجوزهای باشگاه"
        verbose_name_plural = "گروه‌های مجوز باشگاه"
        ordering = ["name","pk"]
        constraints = [models.UniqueConstraint(fields=["gym","name_key"], name="unique_gym_permission_team_name")]

    def __str__(self):
        return f"{self.name} ({self.gym})"
