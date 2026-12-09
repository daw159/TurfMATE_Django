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
from core.permissions import role_required
from core.services.booking import TRANSITIONS, change_status, create_booking
from core.services.pricing import LOCAL_ZONE

from .booking_forms import BookingFilterForm, ManualBookingForm, OwnerBookingQuoteForm


STATUS_TABS = (
    ("all", "All"),
    (Booking.Status.PENDING, "Pending"),
    (Booking.Status.CONFIRMED, "Confirmed"),
    (Booking.Status.COMPLETED, "Completed"),
    (Booking.Status.CANCELLED, "Cancelled"),
    (Booking.Status.REJECTED, "Rejected"),
)


def _owned_bookings(owner):
    return Booking.objects.filter(turf__facility__owner=owner).select_related("turf__facility", "created_by")


@role_required(User.Role.OWNER)
@require_safe
@never_cache
def bookings(request):
    filters = BookingFilterForm(request.GET or None, owner=request.user)
    owned = _owned_bookings(request.user)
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
    return render(request, "owner/bookings.html", {
        "kind": "bookings", "filters": filters, "summary": summary,
        "status_tabs": STATUS_TABS, "active_status": active_status,
        "is_filtered": active_status != "all" or any(request.GET.get(field) for field in (
            "facility", "turf", "date_from", "date_to",
        )),
        "turf_options": [
            {"id": turf.pk, "facility": turf.facility_id, "label": filters.fields["turf"].label_from_instance(turf)}
            for turf in filters.owned_turfs
        ],
        "page": Paginator(rows, 24).get_page(request.GET.get("page")),
    })


@role_required(User.Role.OWNER)
@require_safe
@never_cache
def detail(request, pk):
    booking = get_object_or_404(_owned_bookings(request.user), pk=pk)
    return render(request, "owner/bookings.html", {
        "kind": "bookings", "booking": booking, "actions": TRANSITIONS.get(booking.status, ()),
    })


@role_required(User.Role.OWNER)
@require_POST
def status(request, pk):
    booking = get_object_or_404(_owned_bookings(request.user), pk=pk)
    try:
        booking = change_status(actor=request.user, booking=booking, status=request.POST.get("status"))
    except ValidationError as error:
        messages.error(request, error.messages[0])
    else:
        messages.success(request, f"Booking {booking.get_status_display().lower()}.")
    return redirect("owner:booking_detail", pk=pk)


@role_required(User.Role.OWNER)
@require_http_methods(["GET", "POST"])
def manual(request):
    form = ManualBookingForm(request.POST if request.method == "POST" else None, owner=request.user)
    if form.is_valid():
        try:
            booking = create_booking(actor=request.user, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "Manual booking confirmed.")
            return redirect("owner:booking_detail", pk=booking.pk)
    return render(request, "owner/bookings.html", {"kind": "bookings", "manual_form": form})


@role_required(User.Role.OWNER)
@require_safe
@never_cache
def manual_quote(request):
    form = OwnerBookingQuoteForm(request.GET, owner=request.user)
    if not form.is_valid():
        return JsonResponse({"error": "Select an available turf and enter valid dates and times."}, status=400)
    return booking_quote_response(form.cleaned_data["turf"], form)
