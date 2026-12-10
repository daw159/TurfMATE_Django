from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Case, Count, F, Q, Sum, Value, When
from django.db.models.functions import Greatest
from django.utils import timezone

from accounts.models import User
from core.models import Booking, Expense, Facility, Payment
from core.services.booking import create_booking, lock_turf


ZERO = Decimal("0.00")
BOOKED_STATUSES = (Booking.Status.CONFIRMED, Booking.Status.COMPLETED)
CLOSED_STATUSES = (Booking.Status.CANCELLED, Booking.Status.REJECTED)


def require_owner(actor):
    if not actor.is_authenticated or not actor.is_active or actor.must_change_password or actor.role != User.Role.OWNER:
        raise PermissionDenied


def owner_facilities(actor):
    require_owner(actor)
    return Facility.objects.filter(owner=actor).order_by("name", "pk")


def owner_expenses(actor):
    return Expense.objects.filter(facility__in=owner_facilities(actor))


def payment_totals(queryset, *, amount="amount", kind="kind"):
    return queryset.aggregate(**_payment_sums(amount, kind))


def _payment_sums(amount, kind):
    return {
        "received": Sum(amount, filter=Q(**{kind: Payment.Kind.RECEIVED}), default=ZERO),
        "refunded": Sum(amount, filter=Q(**{kind: Payment.Kind.REFUNDED}), default=ZERO),
    }


def payment_net():
    sums = _payment_sums("amount", "kind")
    return sums["received"] - sums["refunded"]


def with_payment_balances(bookings):
    return bookings.annotate(
        **_payment_sums("payment__amount", "payment__kind"),
    ).annotate(net_received=F("received") - F("refunded")).annotate(
        outstanding=Case(
            When(status__in=CLOSED_STATUSES, then=Value(ZERO)),
            default=Greatest(F("total_amount") - F("net_received"), Value(ZERO)),
        ),
        payment_status=Case(
            When(status__in=CLOSED_STATUSES, then=Value("Closed")),
            When(total_amount__lte=F("net_received"), then=Value("Paid")),
            When(net_received__gt=0, then=Value("Partially paid")),
            default=Value("Unpaid"),
        ),
    )


def expense_statistics(expenses):
    return expenses.aggregate(count=Count("pk"), total=Sum("amount", default=ZERO),
                              facilities=Count("facility", distinct=True))


def overview_statistics(bookings, payments, expenses):
    booked = bookings.filter(status__in=BOOKED_STATUSES)
    booked_value = booked.aggregate(total=Sum("total_amount", default=ZERO))["total"]
    outstanding = with_payment_balances(booked).aggregate(total=Sum("outstanding", default=ZERO))["total"]
    transactions = payment_totals(payments)
    expense_total = expenses.aggregate(total=Sum("amount", default=ZERO))["total"]
    net_collected = transactions["received"] - transactions["refunded"]
    return {
        "booked": booked_value, "outstanding": outstanding, **transactions,
        "collected": net_collected, "expenses": expense_total, "surplus": net_collected - expense_total,
    }


def _positive_amount(amount):
    if (not isinstance(amount, Decimal) or not amount.is_finite() or amount <= ZERO
            or amount > Decimal("99999999.99") or amount.as_tuple().exponent < -2):
        raise ValidationError({"amount": "Enter a positive amount with up to two decimal places."})


@transaction.atomic
def save_expense(*, actor, facility_id, category, description, amount, expense_date, expense_id=None):
    require_owner(actor)
    _positive_amount(amount)
    allowed = owner_facilities(actor).select_for_update()
    if expense_id is None:
        expense = Expense(created_by=actor)
    else:
        try:
            expense = Expense.objects.select_for_update().get(pk=expense_id, facility__owner=actor)
        except Expense.DoesNotExist as error:
            raise PermissionDenied from error
    try:
        facility = allowed.get(pk=facility_id)
    except Facility.DoesNotExist as error:
        raise PermissionDenied from error
    if facility.deleted_at and expense.facility_id != facility.pk:
        raise ValidationError({"facility": "Choose a facility that is not archived."})
    expense.facility = facility
    expense.category = category.strip()
    expense.description = description.strip()
    expense.amount = amount
    expense.expense_date = expense_date
    expense.full_clean()
    expense.save()
    return expense


def _record_receipt(actor, booking, amount, method, notes):
    _positive_amount(amount)
    if booking.status in CLOSED_STATUSES:
        raise ValidationError("Cannot record payments for cancelled or rejected bookings.")
    totals = payment_totals(booking.payment_set.all())
    if amount > booking.total_amount - (totals["received"] - totals["refunded"]):
        raise ValidationError({"amount": "Payment exceeds the outstanding balance."})
    payment = Payment(booking=booking, recorded_by=actor, amount=amount, method=method,
                      paid_at=timezone.now(), notes=notes.strip())
    payment.full_clean()
    payment.save()
    return payment


@transaction.atomic
def record_payment(*, actor, booking, amount, method, notes=""):
    require_owner(actor)
    turf = lock_turf(booking.turf_id)
    if turf.facility.owner_id != actor.pk:
        raise PermissionDenied
    booking = Booking.objects.select_for_update().get(pk=booking.pk, turf=turf)
    return _record_receipt(actor, booking, amount, method, notes)


@transaction.atomic
def create_booking_with_advance(*, actor, advance, payment_method, payment_notes="", **booking_details):
    require_owner(actor)
    booking = create_booking(actor=actor, **booking_details)
    _record_receipt(actor, booking, advance, payment_method, payment_notes)
    return booking
