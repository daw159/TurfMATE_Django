"""Plan turf repair work and track when it starts and ends."""

from datetime import datetime

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from accounts.models import User
from core.models import Facility, MaintenanceRecord, Turf
from core.permissions import booking_facilities
from core.services.booking import blocking_bookings, lock_operator, lock_turf


Status = MaintenanceRecord.Status
BLOCKING_STATUSES = (Status.PLANNED, Status.IN_PROGRESS)
TRANSITIONS = {
    Status.PLANNED: (Status.IN_PROGRESS, Status.COMPLETED),
    Status.IN_PROGRESS: (Status.COMPLETED,),
}


def maintenance_facilities(actor):
    """Find the facilities where the user can manage repair work."""
    if not actor.is_authenticated or not actor.is_active or actor.must_change_password:
        return Facility.objects.none()
    return booking_facilities(actor).filter(deleted_at__isnull=True)


def maintenance_records(actor):
    """Find repair jobs at facilities the user can manage."""
    records = MaintenanceRecord.objects.filter(turf__facility__in=maintenance_facilities(actor))
    if actor.role == User.Role.STAFF:
        records = records.defer("cost")
    return records


def maintenance_statistics(records):
    """Count all repair jobs and count how many have each status."""
    return records.aggregate(total=Count("pk"), **{
        status: Count("pk", filter=Q(status=status)) for status in Status.values
    })


def _lock_accessible_turfs(actor, *ids):
    """Lock the turfs in order and check that the user can manage each one."""
    try:
        turfs = {pk: lock_turf(pk) for pk in sorted(set(ids))}
    except Turf.DoesNotExist as error:
        raise PermissionDenied from error
    facility_ids = {turf.facility_id for turf in turfs.values()}
    accessible = maintenance_facilities(actor).filter(pk__in=facility_ids)
    if accessible.count() != len(facility_ids):
        raise PermissionDenied
    return turfs


def _locked_record(pk, turf_id):
    """Lock the current repair record if it still belongs to the same turf."""
    try:
        return MaintenanceRecord.objects.select_for_update().get(pk=pk, turf_id=turf_id)
    except MaintenanceRecord.DoesNotExist as error:
        raise ValidationError("This record changed. Reload it before trying again.") from error


def _validate_record(record):
    """Check the repair times and look for bookings that the work would block."""
    times = [record.start_at]
    if record.end_at is not None:
        times.append(record.end_at)
    if any(not isinstance(value, datetime) or timezone.is_naive(value) for value in times):
        raise ValidationError("Enter maintenance dates and times with a time zone.")
    if record.end_at is not None and record.end_at <= record.start_at:
        raise ValidationError({"end_at": "End must be after start."})
    if record.status == Status.COMPLETED and record.end_at is None:
        raise ValidationError({"end_at": "Enter an end time to complete maintenance."})
    record.full_clean()
    if (record.status in BLOCKING_STATUSES
            and blocking_bookings(record.turf, record.start_at, record.end_at).exists()):
        raise ValidationError(
            "This period overlaps a pending or confirmed booking. Choose another period."
        )


@transaction.atomic
def save_maintenance(*, actor, turf_id, description, start_at, end_at, cost=None,
                     record_id=None, original_turf_id=None):
    """Check and save a new or changed repair job for a turf."""
    actor = lock_operator(actor)
    source_id = turf_id if record_id is None else original_turf_id
    turfs = _lock_accessible_turfs(actor, source_id, turf_id)
    if turfs[turf_id].deleted_at is not None:
        raise ValidationError({"turf": "Choose a turf that is not archived."})
    if record_id is None:
        record = MaintenanceRecord(created_by=actor)
    else:
        record = _locked_record(record_id, source_id)
        if record.status not in BLOCKING_STATUSES:
            raise ValidationError("Only planned or in-progress maintenance can be edited.")
    record.turf = turfs[turf_id]
    record.description = description
    record.start_at = start_at
    record.end_at = end_at
    if actor.role == User.Role.OWNER and cost is not None:
        record.cost = cost
    _validate_record(record)
    record.save()
    return record


@transaction.atomic
def change_maintenance_status(*, actor, record, status, end_at=None):
    """Check and save the new repair status. Save the end time when the work is done."""
    actor = lock_operator(actor)
    _lock_accessible_turfs(actor, record.turf_id)
    record = _locked_record(record.pk, record.turf_id)
    if status not in TRANSITIONS.get(record.status, ()):
        raise ValidationError("That action is unavailable for the current maintenance status.")
    record.status = status
    if status == Status.COMPLETED and end_at is not None:
        record.end_at = end_at
    _validate_record(record)
    record.save(update_fields=["status", "end_at"])
    return record
