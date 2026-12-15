"""Store turf bookings and the rules for their saved details."""

from django.conf import settings
from django.db import models
from django.db.models import F, Q


class Booking(models.Model):
    """Store who booked a turf, the time, the price, and the booking status."""
    class Status(models.TextChoices):
        """List the possible states of a booking."""
        PENDING = "pending", "Pending"
        CONFIRMED = "confirmed", "Confirmed"
        REJECTED = "rejected", "Rejected"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class Source(models.TextChoices):
        """List how a booking was made."""
        ONLINE = "online", "Online"
        WALK_IN = "walk_in", "Walk in"
        PHONE = "phone", "Phone"
        WHATSAPP = "whatsapp", "Whatsapp"

    turf = models.ForeignKey("Turf", on_delete=models.PROTECT)
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="bookings")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_bookings")
    customer_name = models.CharField(max_length=150)
    customer_phone = models.CharField(max_length=30)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, choices=Status, default=Status.PENDING)
    source = models.CharField(max_length=20, choices=Source)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def duration_minutes(self):
        """Find how many whole minutes the booking lasts."""
        return int((self.end_at - self.start_at).total_seconds() // 60)

    class Meta:
        """Set rules for booking details and help Django find bookings by time."""
        indexes = [models.Index(fields=["turf", "status", "start_at"], name="booking_availability_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(status__in=["pending", "confirmed", "rejected", "completed", "cancelled"]), name="booking_status_valid"),
            models.CheckConstraint(condition=Q(source__in=["online", "walk_in", "phone", "whatsapp"]), name="booking_source_valid"),
            models.CheckConstraint(condition=Q(end_at__gt=F("start_at")), name="booking_interval"),
            models.CheckConstraint(condition=Q(total_amount__gte=0), name="booking_total_nonnegative"),
            models.CheckConstraint(condition=~Q(source="online") | Q(customer__isnull=False), name="booking_online_customer"),
        ]
