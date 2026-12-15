"""Store booking payments and facility expenses."""

from django.conf import settings
from django.db import models
from django.db.models import Q


class Payment(models.Model):
    """Record money paid for a booking or given back to the customer."""
    class Method(models.TextChoices):
        """List the ways money can be paid."""
        CASH = "cash", "Cash"
        JAZZCASH = "jazzcash", "Jazzcash"
        EASYPAISA = "easypaisa", "Easypaisa"
        BANK_TRANSFER = "bank_transfer", "Bank transfer"
        OTHER = "other", "Other"

    class Kind(models.TextChoices):
        """List whether money was received or given back."""
        RECEIVED = "received", "Received"
        REFUNDED = "refunded", "Refunded"

    booking = models.ForeignKey("Booking", on_delete=models.PROTECT)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    method = models.CharField(max_length=20, choices=Method)
    kind = models.CharField(max_length=20, choices=Kind, default=Kind.RECEIVED)
    paid_at = models.DateTimeField()
    notes = models.TextField(blank=True)

    class Meta:
        """Set the allowed payment choices and require an amount above zero."""
        constraints = [
            models.CheckConstraint(condition=Q(method__in=["cash", "jazzcash", "easypaisa", "bank_transfer", "other"]), name="payment_method_valid"),
            models.CheckConstraint(condition=Q(kind__in=["received", "refunded"]), name="payment_kind_valid"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="payment_positive"),
        ]


class Expense(models.Model):
    """Record what a facility spent money on, how much, and when."""
    facility = models.ForeignKey("Facility", on_delete=models.PROTECT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    category = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    expense_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        """Allow expenses of zero or more."""
        constraints = [
            models.CheckConstraint(condition=Q(amount__gte=0), name="expense_nonnegative"),
        ]
