"""Store items in stock and changes to how much is on hand."""

from django.conf import settings
from django.db import models
from django.db.models import Q


class InventoryItem(models.Model):
    """Store an item, where it is kept, and how much is in stock."""
    facility = models.ForeignKey("Facility", on_delete=models.PROTECT)
    name = models.CharField(max_length=150)
    category = models.CharField(max_length=100, blank=True)
    quantity = models.PositiveIntegerField(default=0)
    unit = models.CharField(max_length=30)
    reorder_level = models.PositiveIntegerField(default=0)
    cost_per_unit = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        """Require the cost per unit to be zero or more when given."""
        constraints = [
            models.CheckConstraint(condition=Q(cost_per_unit__isnull=True) | Q(cost_per_unit__gte=0), name="item_cost_nonnegative"),
        ]


class InventoryTransaction(models.Model):
    """Record when stock is bought, used, or changed."""
    class Kind(models.TextChoices):
        """List the reasons for stock changes."""
        PURCHASE = "purchase", "Purchase"
        USAGE = "usage", "Usage"
        ADJUSTMENT = "adjustment", "Adjustment"

    item = models.ForeignKey("InventoryItem", on_delete=models.PROTECT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    kind = models.CharField(max_length=20, choices=Kind)
    quantity_change = models.IntegerField()
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        """Check that each stock change fits its type and that purchases have a cost."""
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=["purchase", "usage", "adjustment"]), name="inventorytransaction_kind_valid"),
            models.CheckConstraint(condition=(Q(kind="purchase", quantity_change__gt=0) | Q(kind="usage", quantity_change__lt=0) | (Q(kind="adjustment") & ~Q(quantity_change=0))), name="stock_movement_direction"),
            models.CheckConstraint(condition=Q(unit_cost__isnull=True) | Q(unit_cost__gte=0), name="stock_unit_cost_nonnegative"),
            models.CheckConstraint(condition=~Q(kind="purchase") | Q(unit_cost__isnull=False), name="purchase_has_cost"),
        ]
