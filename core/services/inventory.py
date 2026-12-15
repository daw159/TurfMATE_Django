"""Keep track of stock items and changes to how much is on hand."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, DecimalField, F, Q, Sum

from accounts.models import User
from core.models import Facility, InventoryItem, InventoryTransaction
from core.permissions import staff_facilities

MAX_MOVEMENT = 100_000_000
MAX_BALANCE = 2_147_483_647
ITEM_FIELDS = ("name", "category", "unit", "reorder_level")
Kind = InventoryTransaction.Kind
LOW_STOCK = Q(is_active=True, quantity__lte=F("reorder_level"))


def inventory_facilities(actor):
    """Find the facilities where the user can manage stock."""
    if not actor.is_authenticated or not actor.is_active or actor.must_change_password:
        return Facility.objects.none()
    if actor.role == User.Role.OWNER:
        return Facility.objects.filter(owner=actor, deleted_at__isnull=True)
    return staff_facilities(actor)


def inventory_items(actor):
    """Find items at the facilities where the user can manage stock."""
    return InventoryItem.objects.filter(facility__in=inventory_facilities(actor))


def inventory_statistics(items, *, include_cost):
    """Count stock items and units. Add up their value when asked."""
    stats = items.aggregate(total=Count("pk"), active=Count("pk", filter=Q(is_active=True)),
                            low=Count("pk", filter=LOW_STOCK), out=Count("pk", filter=Q(is_active=True, quantity=0)))
    totals = {"units": Sum("quantity", default=0)}
    if include_cost:
        totals["stock_value"] = Sum(F("quantity") * F("cost_per_unit"), default=0, output_field=DecimalField())
    return stats, items.filter(is_active=True).aggregate(**totals)


def _write_actor(actor):
    """Lock the staff account before changing stock."""
    if actor.role == User.Role.STAFF:
        # M06 grant changes lock the same account before modifying assignments.
        return User.objects.select_for_update().get(pk=actor.pk)
    return actor


def _locked_facility(actor, facility_id):
    """Find and lock a facility where the user can manage stock."""
    facility = inventory_facilities(actor).select_for_update().filter(pk=facility_id).first()
    if facility is None:
        raise PermissionDenied
    return facility


def _locked_item(actor, item_id):
    """Find and lock a stock item and its facility."""
    item = inventory_items(actor).select_for_update().filter(pk=item_id).first()
    if item is None:
        raise PermissionDenied
    _locked_facility(actor, item.facility_id)
    return item


@transaction.atomic
def save_item(*, actor, details, item_id=None, facility_id=None):
    """Save a new or changed stock item. Let owners set the cost."""
    actor = _write_actor(actor)
    if item_id is None:
        item = InventoryItem(facility=_locked_facility(actor, facility_id))
    else:
        item = _locked_item(actor, item_id)

    fields = list(ITEM_FIELDS)
    if actor.role == User.Role.OWNER:
        fields.append("cost_per_unit")
    for field in fields:
        setattr(item, field, details[field])
    item.full_clean()
    item.save(update_fields=[*fields, "updated_at"] if item_id is not None else None)
    return item


@transaction.atomic
def set_item_active(*, actor, item_id, active):
    """Let the owner turn a stock item on or off."""
    if actor.role != User.Role.OWNER:
        raise PermissionDenied
    item = _locked_item(actor, item_id)
    item.is_active = active
    item.save(update_fields=["is_active", "updated_at"])
    return item


@transaction.atomic
def record_movement(*, actor, item_id, kind, quantity_change, unit_cost=None, notes=""):
    """Check the stock change, then save it and update how much stock is on hand."""
    actor = _write_actor(actor)
    if actor.role != User.Role.OWNER and (kind == Kind.PURCHASE or unit_cost is not None):
        raise PermissionDenied
    item = _locked_item(actor, item_id)
    if not item.is_active:
        raise ValidationError("Activate this item before recording stock movements.")
    if type(quantity_change) is not int or not 1 <= abs(quantity_change) <= MAX_MOVEMENT:
        raise ValidationError("Enter a whole-number stock change from 1 to 100,000,000 units.")
    if kind not in Kind.values or (kind == Kind.PURCHASE and quantity_change < 0) or (
        kind == Kind.USAGE and quantity_change > 0
    ):
        raise ValidationError("Choose a movement type that matches the stock change.")
    if kind == Kind.PURCHASE and unit_cost is None:
        raise ValidationError({"unit_cost": "Enter the actual unit cost for this purchase."})
    if len(notes) > 255:
        raise ValidationError({"notes": "Use 255 characters or fewer."})

    balance = item.quantity + quantity_change
    if balance < 0:
        raise ValidationError(f"Insufficient stock. Available: {item.quantity} {item.unit}.")
    if balance > MAX_BALANCE:
        raise ValidationError("This movement would exceed the stock quantity limit.")

    movement = InventoryTransaction(
        item=item, created_by=actor, kind=kind, quantity_change=quantity_change,
        unit_cost=unit_cost, notes=notes,
    )
    movement.full_clean()
    item.quantity = balance
    item.save(update_fields=["quantity", "updated_at"])
    movement.save()
    return movement
