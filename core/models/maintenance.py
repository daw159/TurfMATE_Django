"""Store repair work done on turfs."""

from django.conf import settings
from django.db import models
from django.db.models import F, Q


class MaintenanceRecord(models.Model):
    """Store the work, cost, times, and status of a turf repair job."""
    class Status(models.TextChoices):
        """List whether repair work is planned, started, or finished."""
        PLANNED = "planned", "Planned"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"

    turf = models.ForeignKey("Turf", on_delete=models.PROTECT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    description = models.CharField(max_length=255)
    cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status, default=Status.PLANNED)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        """Set rules for repair status, start and end times, and cost."""
        constraints = [
            models.CheckConstraint(condition=Q(status__in=["planned", "in_progress", "completed"]), name="maintenancerecord_status_valid"),
            models.CheckConstraint(condition=Q(end_at__isnull=True) | Q(end_at__gt=F("start_at")), name="maintenance_interval"),
            models.CheckConstraint(condition=~Q(status="completed") | Q(end_at__isnull=False), name="maintenance_completed_end"),
            models.CheckConstraint(condition=Q(cost__gte=0), name="maintenance_cost_nonnegative"),
        ]
