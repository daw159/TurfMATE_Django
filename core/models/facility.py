"""Store facilities, turfs, prices, and staff access."""

from django.conf import settings
from django.db import models, router, transaction
from django.db.models import F, Q


class Facility(models.Model):
    """Store a place to play, its owner, and its approval status."""
    class ApprovalStatus(models.TextChoices):
        """List the possible results of a facility review."""
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        SUSPENDED = "suspended", "Suspended"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="facilities")
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    is_active = models.BooleanField(default=True)
    approval_status = models.CharField(max_length=20, choices=ApprovalStatus, default=ApprovalStatus.PENDING)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="reviewed_facilities")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_reason = models.TextField(blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        """Use the facility name when showing it as text."""
        return self.name

    def save(self, *args, **kwargs):
        """Save the facility and ask for a new review if its name, owner, or address changes."""
        update_fields = kwargs.get("update_fields")
        identity = {"name", "owner_id", "address"}
        if self._state.adding:
            return super().save(*args, **kwargs)
        if update_fields is not None:
            written = set(update_fields)
            if "owner" in written:
                written.add("owner_id")
            identity &= written
        if not identity:
            return super().save(*args, **kwargs)
        database = kwargs.get("using") or router.db_for_write(type(self), instance=self)
        with transaction.atomic(using=database):
            before = type(self).objects.using(database).select_for_update().values(*identity).get(pk=self.pk)
            if any(getattr(self, field) != before[field] for field in identity):
                self.approval_status = self.ApprovalStatus.PENDING
                self.reviewer_id = None
                self.reviewed_at = None
                self.review_reason = ""
                if update_fields is not None:
                    kwargs["update_fields"] = set(update_fields) | {
                        "approval_status", "reviewer", "reviewed_at", "review_reason", "updated_at",
                    }
            return super().save(*args, **kwargs)

    class Meta:
        """Limit the facility's review status to the allowed choices."""
        constraints = [
            models.CheckConstraint(condition=Q(approval_status__in=["pending", "approved", "rejected", "suspended"]), name="facility_approval_status_valid"),
        ]


class Turf(models.Model):
    """Store a turf's facility, sport, hourly price, and status."""
    class Sport(models.TextChoices):
        """List the sports a turf can be used for."""
        CRICKET = "cricket", "Cricket"
        FOOTBALL = "football", "Football"
        PADEL = "padel", "Padel"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        """List whether the turf is active, inactive, or under repair."""
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"
        MAINTENANCE = "maintenance", "Maintenance"

    facility = models.ForeignKey("Facility", on_delete=models.PROTECT)
    name = models.CharField(max_length=150)
    sport = models.CharField(max_length=20, choices=Sport)
    hourly_price = models.DecimalField(max_digits=10, decimal_places=2)
    capacity = models.PositiveSmallIntegerField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status, default=Status.ACTIVE)
    deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        """Set rules for the turf's sport, status, price, and player limit."""
        constraints = [
            models.CheckConstraint(condition=Q(sport__in=["cricket", "football", "padel", "other"]), name="turf_sport_valid"),
            models.CheckConstraint(condition=Q(status__in=["active", "inactive", "maintenance"]), name="turf_status_valid"),
            models.CheckConstraint(condition=Q(hourly_price__gte=0), name="turf_price_nonnegative"),
            models.CheckConstraint(condition=Q(capacity__gt=0) | Q(capacity__isnull=True), name="turf_positive_capacity"),
        ]


class PricingRule(models.Model):
    """Store a special price and the days and times when it applies."""
    turf = models.ForeignKey("Turf", on_delete=models.PROTECT)
    name = models.CharField(max_length=100)
    weekday = models.PositiveSmallIntegerField(null=True, blank=True)
    start_time = models.TimeField()
    end_time = models.TimeField()
    valid_from = models.DateField(null=True, blank=True)
    valid_to = models.DateField(null=True, blank=True)
    hourly_price = models.DecimalField(max_digits=10, decimal_places=2)
    is_active = models.BooleanField(default=True)

    class Meta:
        """Set rules for the price, dates, and times."""
        constraints = [
            models.CheckConstraint(condition=Q(weekday__lte=6) | Q(weekday__isnull=True), name="price_day_valid"),
            models.CheckConstraint(condition=Q(valid_from__isnull=True) | Q(valid_to__isnull=True) | Q(valid_to__gte=F("valid_from")), name="price_ordered_dates"),
            models.CheckConstraint(condition=~Q(start_time=F("end_time")), name="price_distinct_times"),
            models.CheckConstraint(condition=Q(hourly_price__gte=0), name="price_nonnegative"),
        ]


class StaffAssignment(models.Model):
    """Store which staff member can work at a facility and who gave them access."""
    facility = models.ForeignKey("Facility", on_delete=models.PROTECT)
    staff = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="assignments")
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="issued_assignments")
    assigned_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        """Allow only one record for each staff member at each facility."""
        constraints = [
            models.UniqueConstraint(fields=["facility", "staff"], name="unique_facility_staff"),
        ]
