from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import F

from accounts.models import User
from core.models import Facility, StaffAssignment


def operational_facilities():
    return Facility.objects.filter(
        is_active=True, approval_status=Facility.ApprovalStatus.APPROVED, deleted_at__isnull=True,
        owner__is_active=True,
    )


def staff_facilities(user):
    if user.role != User.Role.STAFF or not user.is_active or user.must_change_password:
        return Facility.objects.none()
    assignments = StaffAssignment.objects.filter(
        staff=user, is_active=True, assigned_by_id=F("facility__owner_id"),
    )
    return operational_facilities().filter(pk__in=assignments.values("facility_id"))


def booking_facilities(user):
    if user.role == User.Role.OWNER:
        return Facility.objects.filter(owner=user)
    return staff_facilities(user)


def role_required(role):
    def decorate(view):
        @login_required
        @wraps(view)
        def guarded(request, *args, **kwargs):
            if request.user.role != role:
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return guarded
    return decorate
