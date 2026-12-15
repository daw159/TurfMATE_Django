from calendar import day_name
from datetime import datetime, time, timedelta

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from accounts.models import User
from core import operations_views
from core.models import Booking, PricingRule, Turf
from core.permissions import role_required, staff_facilities
from core.services.booking import BLOCKING_STATUSES, daily_slots, eligible_turfs
from core.services.pricing import LOCAL_ZONE


staff_required = role_required(User.Role.STAFF)
bookings = staff_required(operations_views.bookings)
detail = staff_required(operations_views.detail)
status = staff_required(operations_views.status)
manual = staff_required(operations_views.manual)
manual_quote = staff_required(operations_views.manual_quote)


@staff_required
@require_safe
@never_cache
def dashboard(request):
    """Show staff their facilities, booking counts, and upcoming bookings."""
    facilities = staff_facilities(request.user).order_by("name", "pk")
    rows = operations_views.scoped_bookings(facilities)
    now = timezone.now()
    today = datetime.combine(now.astimezone(LOCAL_ZONE).date(), time.min, tzinfo=LOCAL_ZONE)
    counts = rows.aggregate(
        today=Count("pk", filter=Q(start_at__lt=today + timedelta(days=1), end_at__gt=today)
                    & ~Q(status__in=(Booking.Status.REJECTED, Booking.Status.CANCELLED))),
        pending=Count("pk", filter=Q(status=Booking.Status.PENDING)),
        confirmed=Count("pk", filter=Q(status=Booking.Status.CONFIRMED)),
        completed=Count("pk", filter=Q(status=Booking.Status.COMPLETED)),
    )
    return render(request, "staff/dashboard.html", {
        "title": "Staff dashboard", "facilities": facilities,
        "stats": (("Today’s bookings", counts["today"]), ("Pending requests", counts["pending"]),
                  ("Confirmed", counts["confirmed"]), ("Completed", counts["completed"])),
        "upcoming": rows.filter(status__in=BLOCKING_STATUSES, end_at__gt=now).order_by("start_at", "pk")[:8],
        "pending": rows.filter(status=Booking.Status.PENDING).order_by("start_at", "pk")[:5],
    })


@staff_required
@require_safe
@never_cache
def facilities(request):
    """Show staff their assigned facilities, turfs, and prices."""
    rows = staff_facilities(request.user).order_by("name", "pk")
    turfs = Turf.objects.filter(facility__in=rows, deleted_at__isnull=True).select_related("facility").order_by(
        "facility__name", "name", "pk",
    )
    rules = PricingRule.objects.filter(turf__in=turfs).select_related("turf__facility").order_by(
        "turf__facility__name", "turf__name", "name", "pk",
    )
    return render(request, "staff/facilities.html", {
        "title": "Facilities & Pricing", "kind": "facilities", "facilities": rows, "turfs": turfs,
        "rates": [(rule, "Every day" if rule.weekday is None else day_name[rule.weekday]) for rule in rules],
    })


@staff_required
@require_safe
@never_cache
def availability(request, pk):
    """Get the free and busy times for a turf at a staff member's assigned facility."""
    turf = get_object_or_404(eligible_turfs().filter(
        facility__in=staff_facilities(request.user),
    ).select_related("facility"), pk=pk)
    try:
        day = forms.DateField(input_formats=["%Y-%m-%d"]).clean(request.GET.get("date"))
        slots = daily_slots(turf, day)
    except ValidationError:
        return JsonResponse({"error": "Choose a valid date for this turf."}, status=400)
    return JsonResponse({"slots": slots})
