"""Check booking times and prices, save bookings, and change their status."""

import re
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import User
from core.models import Booking, Facility, MaintenanceRecord, Turf
from core.permissions import operational_facilities, staff_facilities

from .pricing import LOCAL_ZONE, quote


MIN_DURATION = timedelta(minutes=30)
MAX_DURATION = timedelta(hours=12)
BLOCKING_STATUSES = (Booking.Status.PENDING, Booking.Status.CONFIRMED)
TRANSITIONS = {
    Booking.Status.PENDING: (Booking.Status.CONFIRMED, Booking.Status.REJECTED),
    Booking.Status.CONFIRMED: (Booking.Status.COMPLETED, Booking.Status.CANCELLED),
}


def eligible_facilities():
    """Find facilities that can take bookings."""
    return operational_facilities()


def eligible_turfs():
    """Find active turfs that can take bookings."""
    return Turf.objects.filter(
        facility__in=eligible_facilities(), status=Turf.Status.ACTIVE, deleted_at__isnull=True,
    )


def validate_interval(start_at, end_at):
    """Check that the booking is in the future and lasts 30 minutes to 12 hours."""
    if any(not isinstance(value, datetime) or timezone.is_naive(value) for value in (start_at, end_at)):
        raise ValidationError("Enter a start and end date and time with a time zone.")
    try:
        duration = end_at.astimezone(UTC) - start_at.astimezone(UTC)
    except OverflowError as error:
        raise ValidationError("Enter a valid booking interval.") from error
    if duration <= timedelta(0):
        raise ValidationError("End must be after start.")
    if not MIN_DURATION <= duration <= MAX_DURATION:
        raise ValidationError("A booking must last between 30 minutes and 12 hours.")
    if start_at <= timezone.now():
        raise ValidationError("Choose a start time in the future.")
    return duration


def validate_phone(phone):
    """Check the phone number has at least seven digits and uses allowed signs."""
    if not re.fullmatch(r"[+0-9 ()-]{7,30}", phone) or sum(character.isdigit() for character in phone) < 7:
        raise ValidationError("Enter a valid contact phone number with at least seven digits.")


def _require_eligible(turf):
    """Stop the booking if the turf or its facility is closed for bookings."""
    facility = turf.facility
    if (turf.status != Turf.Status.ACTIVE or turf.deleted_at or facility.deleted_at
            or not facility.is_active or facility.approval_status != Facility.ApprovalStatus.APPROVED):
        raise ValidationError("This turf is currently unavailable for booking.")


def blocking_bookings(turf, start_at, end_at):
    """Find pending or confirmed bookings that use any of the chosen time."""
    bookings = Booking.objects.filter(
        turf=turf, status__in=BLOCKING_STATUSES, end_at__gt=start_at,
    )
    if end_at is not None:
        bookings = bookings.filter(start_at__lt=end_at)
    return bookings


def _blocks(turf, start_at, end_at, *, excluding=None):
    """Find bookings and repair work that block the chosen time."""
    bookings = blocking_bookings(turf, start_at, end_at)
    if excluding is not None:
        bookings = bookings.exclude(pk=excluding)
    maintenance = MaintenanceRecord.objects.filter(
        Q(end_at__gt=start_at) | Q(end_at__isnull=True), turf=turf,
        status__in=(MaintenanceRecord.Status.PLANNED, MaintenanceRecord.Status.IN_PROGRESS),
        start_at__lt=end_at,
    )
    intervals = list(bookings.values_list("start_at", "end_at", "status"))
    intervals.extend((start, end, "maintenance") for start, end in maintenance.values_list("start_at", "end_at"))
    return intervals


def _status(start_at, end_at, blocks):
    """Tell if the time is free, booked, waiting for approval, or blocked for repairs."""
    statuses = {status for start, end, status in blocks if start < end_at and (end is None or end > start_at)}
    if Booking.Status.CONFIRMED in statuses:
        return "booked"
    if Booking.Status.PENDING in statuses:
        return "pending"
    return "maintenance" if "maintenance" in statuses else "available"


def _require_available(turf, start_at, end_at, *, excluding=None):
    """Stop the booking if another booking or repair job uses any of the chosen time."""
    status = _status(start_at, end_at, _blocks(turf, start_at, end_at, excluding=excluding))
    if status == "maintenance":
        raise ValidationError("Maintenance blocks part of this interval. Choose another time.")
    if status != "available":
        raise ValidationError("Part of this interval is booked or pending approval. Choose another time.")


def daily_slots(turf, day):
    """Show the status of each hour on the chosen day."""
    _require_eligible(turf)
    if day == datetime.max.date():
        raise ValidationError("Choose a valid booking date.")
    start = datetime.combine(day, time.min, tzinfo=LOCAL_ZONE)
    end = start + timedelta(days=1)
    now = timezone.now()
    blocks = _blocks(turf, start, end) if day >= now.astimezone(LOCAL_ZONE).date() else []
    slots = []
    for hour in range(24):
        first = start + timedelta(hours=hour)
        last = first + timedelta(hours=1)
        slots.append({
            "start_at": first.strftime("%Y-%m-%dT%H:%M"),
            "end_at": last.strftime("%Y-%m-%dT%H:%M"),
            "label": f"{first:%H:%M}–{last:%H:%M}",
            "status": "past" if first <= now else _status(first, last, blocks),
        })
    return slots


def booking_quote(turf, start_at, end_at):
    """Check that the turf is free and get the price for the chosen time."""
    duration = validate_interval(start_at, end_at)
    _require_eligible(turf)
    _require_available(turf, start_at, end_at)
    result = quote(turf, start_at, end_at)
    if result["total"] > Decimal("99999999.99"):
        raise ValidationError("The price exceeds the amount supported for one booking.")
    result["duration_minutes"] = duration // timedelta(minutes=1)
    return result


def lock_turf(turf_id):
    """Lock the turf so two changes cannot happen at the same time."""
    return Turf.objects.select_related("facility").select_for_update().get(pk=turf_id)


def lock_operator(actor):
    """Check that an owner or staff member can act. Lock the staff account."""
    if not actor.is_authenticated or not actor.is_active:
        raise PermissionDenied
    if actor.role == User.Role.STAFF:
        # Assignment writers lock this account before changing its grants.
        actor = User.objects.select_for_update().get(pk=actor.pk)
        if actor.role != User.Role.STAFF or not actor.is_active or actor.must_change_password:
            raise PermissionDenied
    elif actor.role != User.Role.OWNER:
        raise PermissionDenied
    return actor


def _require_operator_access(actor, turf):
    """Check that the owner or staff member can manage bookings for the turf."""
    if actor.role == User.Role.OWNER:
        allowed = turf.facility.owner_id == actor.pk
    else:
        allowed = staff_facilities(actor).filter(pk=turf.facility_id).exists()
    if not allowed:
        raise PermissionDenied


@transaction.atomic
def create_booking(*, actor, turf, start_at, end_at, customer_phone, source, customer_name="", notes=""):
    """Check times and price again, then save a request or confirm a staff or owner booking."""
    if not actor.is_authenticated or not actor.is_active:
        raise PermissionDenied
    if source == Booking.Source.ONLINE:
        if actor.role != User.Role.CUSTOMER:
            raise PermissionDenied
        customer = actor
        customer_name = actor.name.strip() or actor.email[:150]
        status = Booking.Status.PENDING
    elif source in (Booking.Source.WALK_IN, Booking.Source.PHONE, Booking.Source.WHATSAPP):
        actor = lock_operator(actor)
        customer = None
        status = Booking.Status.CONFIRMED
    else:
        raise ValidationError("Choose a valid booking source.")

    turf = lock_turf(turf.pk)
    if customer is None:
        _require_operator_access(actor, turf)
    customer_name = customer_name.strip()
    customer_phone = customer_phone.strip()
    if not customer_name or len(customer_name) > 150:
        raise ValidationError("Enter a customer name of 150 characters or fewer.")
    validate_phone(customer_phone)
    result = booking_quote(turf, start_at, end_at)
    return Booking.objects.create(
        turf=turf, customer=customer, created_by=actor, customer_name=customer_name,
        customer_phone=customer_phone, start_at=start_at, end_at=end_at, total_amount=result["total"],
        status=status, source=source, notes=notes,
    )


@transaction.atomic
def change_status(*, actor, booking, status):
    """Lock the turf and check if the booking can move to the new status."""
    actor = lock_operator(actor)
    turf = lock_turf(booking.turf_id)
    _require_operator_access(actor, turf)
    booking = Booking.objects.select_for_update().get(pk=booking.pk, turf=turf)
    if status not in TRANSITIONS.get(booking.status, ()):
        raise ValidationError("That action is unavailable for the current booking status.")
    if status == Booking.Status.CONFIRMED:
        _require_eligible(turf)
        _require_available(turf, booking.start_at, booking.end_at, excluding=booking.pk)
    booking.status = status
    booking.save(update_fields=["status", "updated_at"])
    return booking
