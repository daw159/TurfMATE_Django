from datetime import date, datetime, time, timedelta

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts.models import User
from core.booking_views import booking_quote_response
from core.models import Booking
from core.permissions import booking_facilities
from core.services.booking import TRANSITIONS, change_status, create_booking
from core.services.finance import with_payment_balances
from core.services.pricing import LOCAL_ZONE

from .operations_forms import BookingFilterForm, BookingQuoteForm, ManualBookingForm


STATUS_TABS = (
    ("all", "All"),
    (Booking.Status.PENDING, "Pending"),
    (Booking.Status.CONFIRMED, "Confirmed"),
    (Booking.Status.COMPLETED, "Completed"),
    (Booking.Status.CANCELLED, "Cancelled"),
    (Booking.Status.REJECTED, "Rejected"),
)


def scoped_bookings(facilities):
    """Find bookings for the given facilities."""
    return Booking.objects.filter(turf__facility__in=facilities).select_related("turf__facility")


@require_safe
@never_cache
def bookings(request):
    """Show the bookings the user can see and let them narrow down the list."""
    facilities = booking_facilities(request.user)
    filters = BookingFilterForm(request.GET or None, facilities=facilities)
    owned = scoped_bookings(facilities)
    counts = dict(owned.values("status").annotate(total=Count("pk")).values_list("status", "total"))
    summary = [
        (status, "Pending requests" if status == Booking.Status.PENDING else label, counts.get(status, 0))
        for status, label in STATUS_TABS[1:5]
    ]
    active_status = filters["status"].value() or "all"
    rows = owned.order_by("-start_at", "-pk")
    if filters.is_valid():
        criteria = filters.cleaned_data
        if criteria["facility"]:
            rows = rows.filter(turf__facility=criteria["facility"])
        if criteria["turf"]:
            rows = rows.filter(turf=criteria["turf"])
        if active_status != "all":
            rows = rows.filter(status=criteria["status"])
        if criteria["date_from"] and criteria["date_from"] > date.min:
            start = datetime.combine(criteria["date_from"], time.min, tzinfo=LOCAL_ZONE)
            rows = rows.filter(end_at__gt=start)
        if criteria["date_to"] and criteria["date_to"] < date.max:
            end = datetime.combine(criteria["date_to"] + timedelta(days=1), time.min, tzinfo=LOCAL_ZONE)
            rows = rows.filter(start_at__lt=end)
    elif filters.is_bound:
        rows = rows.none()
    if request.user.role == User.Role.OWNER:
        rows = with_payment_balances(rows)
    return render(request, "owner/bookings.html", {
        "kind": "bookings", "portal": request.user.role, "filters": filters, "summary": summary,
        "status_tabs": STATUS_TABS, "active_status": active_status,
        "is_filtered": active_status != "all" or any(request.GET.get(field) for field in (
            "facility", "turf", "date_from", "date_to",
        )),
        "turf_options": [
            {"id": turf.pk, "facility": turf.facility_id, "label": filters.fields["turf"].label_from_instance(turf)}
            for turf in filters.scoped_turfs
        ],
        "page": Paginator(rows, 24).get_page(request.GET.get("page")),
    })


@require_safe
@never_cache
def detail(request, pk):
    """Show one booking the user can see."""
    booking = get_object_or_404(scoped_bookings(booking_facilities(request.user)), pk=pk)
    return render_detail(request, booking)


def render_detail(request, booking, **context):
    """Show the booking and the changes the user can make to its status."""
    return render(request, "owner/bookings.html", {
        "kind": "bookings", "portal": request.user.role, "booking": booking, "actions": TRANSITIONS.get(booking.status, ()),
        **context,
    })


@require_POST
def status(request, pk):
    """Try to change a booking's status and show the result."""
    booking = get_object_or_404(scoped_bookings(booking_facilities(request.user)), pk=pk)
    try:
        booking = change_status(actor=request.user, booking=booking, status=request.POST.get("status"))
    except ValidationError as error:
        messages.error(request, error.messages[0])
    else:
        messages.success(request, f"Booking {booking.get_status_display().lower()}.")
    return redirect(f"{request.user.role}:booking_detail", pk=pk)


@require_http_methods(["GET", "POST"])
def manual(request, form_class=ManualBookingForm, create_with_advance=None, initial=None):
    """Show the booking form and save the booking with any money paid up front."""
    form = form_class(request.POST if request.method == "POST" else None,
                      facilities=booking_facilities(request.user), initial=initial)
    if form.is_valid():
        details = form.cleaned_data.copy()
        advance = details.pop("advance", None)
        method = details.pop("payment_method", None)
        notes = details.pop("payment_notes", "")
        submission = details.pop("submission", "")
        try:
            if advance:
                booking_pk = create_with_advance(actor=request.user, submission=submission, advance=advance,
                                                 payment_method=method, payment_notes=notes, **details)
            else:
                booking_pk = create_booking(actor=request.user, **details).pk
        except ValidationError as error:
            if hasattr(error, "error_dict"):
                for field, errors in error.message_dict.items():
                    field = "advance" if field == "amount" else field
                    form.add_error(field if field in form.fields else None, errors)
            else:
                form.add_error(None, error)
                if initial:
                    form.data = form.data.copy()
                    form.data["submission"] = initial["submission"]
        else:
            messages.success(request, "Manual booking confirmed.")
            return redirect(f"{request.user.role}:booking_detail", pk=booking_pk)
    return render(request, "owner/bookings.html", {"kind": "bookings", "portal": request.user.role, "manual_form": form})


@require_safe
@never_cache
def manual_quote(request):
    """Get the price for a booking made by staff or an owner."""
    form = BookingQuoteForm(request.GET, facilities=booking_facilities(request.user))
    if not form.is_valid():
        return JsonResponse({"error": "Select an available turf and enter valid dates and times."}, status=400)
    return booking_quote_response(form.cleaned_data["turf"], form)
