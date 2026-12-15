"""Manage staff accounts and the facilities where they can work."""

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef

from accounts.models import User
from core.models import StaffAssignment
from core.permissions import operational_facilities


def owner_assignments(owner):
    """Find staff assignments made by the owner at their own facilities."""
    return StaffAssignment.objects.filter(facility__owner=owner, assigned_by=owner)


def assignable_facilities(owner):
    """Find the owner's facilities that are open and can take bookings."""
    return operational_facilities().filter(owner=owner)


def owner_staff(owner):
    """List the owner's staff and show who can use at least one facility."""
    assignments = owner_assignments(owner)
    return User.objects.filter(role=User.Role.STAFF, pk__in=assignments.values("staff_id")).annotate(
        has_access=Exists(assignments.filter(
            staff_id=OuterRef("pk"), is_active=True, facility__in=assignable_facilities(owner),
        )),
    )


def shared_staff(owner, member):
    """Check if the staff member has an assignment outside this owner's list."""
    return member.assignments.exclude(facility__owner=owner, assigned_by=owner).exists()


def _lock_member(owner, member):
    """Check the owner's access and lock the staff account when there is one."""
    if not owner.is_authenticated or not owner.is_active or owner.role != User.Role.OWNER:
        raise PermissionDenied
    if member is not None:
        member = User.objects.select_for_update().filter(pk=member.pk, role=User.Role.STAFF).first()
        if member is None or not owner_assignments(owner).filter(staff=member).exists():
            raise PermissionDenied
    return member


@transaction.atomic
def save_staff(*, owner, facility_ids, name, email, phone, member=None, password=None):
    """Add or update a staff account and set the facilities it can use."""
    member = _lock_member(owner, member)
    ids = set(facility_ids)
    approved = set(assignable_facilities(owner).select_for_update().filter(pk__in=ids).values_list("pk", flat=True))
    if approved != ids:
        raise ValidationError("Choose only your approved, active facilities.")
    if member is None:
        if not ids:
            raise ValidationError("Choose at least one facility.")
        if not password:
            raise ValidationError("Set a temporary password.")
        member = User(name=name, email=User.objects.normalize_email(email), phone=phone,
                      role=User.Role.STAFF, must_change_password=True)
        validate_password(password, member)
        member.set_password(password)
        member.save()
    elif not shared_staff(owner, member):
        member.name, member.email, member.phone = name, email, phone
        member.save(update_fields=["name", "email", "phone"])

    owner_assignments(owner).filter(staff=member).exclude(facility_id__in=ids).update(is_active=False)
    for facility_id in sorted(ids):
        StaffAssignment.objects.update_or_create(
            facility_id=facility_id, staff=member, defaults={"assigned_by": owner, "is_active": True},
        )
    return member


@transaction.atomic
def set_staff_access(*, owner, member, active):
    """Turn a staff member's access to this owner's facilities on or off."""
    member = _lock_member(owner, member)
    assignments = owner_assignments(owner).filter(staff=member)
    if active:
        ids = list(assignable_facilities(owner).select_for_update().filter(
            pk__in=assignments.values("facility_id"),
        ).values_list("pk", flat=True))
        if not member.is_active or not ids:
            raise ValidationError("This account has no eligible facility access to enable.")
        assignments = assignments.filter(facility_id__in=ids)
    assignments.update(is_active=active)
