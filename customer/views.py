from calendar import day_name
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import F, Prefetch, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from accounts.models import User
from core.booking_forms import BookingIntervalForm
from core.booking_views import booking_quote_response
from core.models import Booking, Facility, Turf
from core.permissions import role_required, staff_facilities
from core.services.booking import create_booking, daily_slots, eligible_facilities, eligible_turfs
from core.services.finance import with_payment_balances
from core.services.pricing import LOCAL_ZONE
from core.services.reporting import breakdown

from .forms import CustomerBookingForm


def visible_facilities(user):
    """Find the facilities this user can see."""
    return staff_facilities(user) if getattr(user, "role", None) == User.Role.STAFF else eligible_facilities()


def visible_turfs(user=None):
    """Find turfs open for booking. Give staff only turfs at their assigned facilities."""
    turfs = eligible_turfs()
    if getattr(user, "role", None) == User.Role.STAFF:
        turfs = turfs.filter(facility__in=staff_facilities(user))
    return turfs.select_related("facility").order_by("name", "pk")


@require_safe
def browse(request):
    """Show turfs and let people search by name, place, or sport."""
    turfs = visible_turfs()
    query = request.GET.get("q", "").strip()[:100]
    sport = request.GET.get("sport", "")
    if query:
        turfs = turfs.filter(
            Q(name__icontains=query) | Q(facility__name__icontains=query)
            | Q(facility__city__icontains=query) | Q(facility__address__icontains=query),
        )
        
    if sport:
        turfs = turfs.filter(sport=sport)
    return render(request, "customer/catalog.html", {
        "page": Paginator(turfs, 24).get_page(request.GET.get("page")),
        "query": query, "sport": sport, "sports": Turf.Sport.choices,
    })


@require_safe
def facilities(request):
    """Show facilities that take bookings and let people search for them."""
    query = request.GET.get("q", "").strip()[:100]
    rows = eligible_facilities().order_by("name", "pk")
    if query:
        rows = rows.filter(Q(name__icontains=query) | Q(city__icontains=query) | Q(address__icontains=query))
    return render(request, "customer/catalog.html", {
        "page": Paginator(rows, 24).get_page(request.GET.get("page")), "query": query, "facilities": True,
    })


@require_safe
def turf_detail(request, pk):
    """Show turf details and the booking form."""
    turf = get_object_or_404(visible_turfs(request.user), pk=pk)
    phone = request.user.phone if request.user.is_authenticated and request.user.role == User.Role.CUSTOMER else ""
    return _render_turf(request, turf, CustomerBookingForm(initial={"customer_phone": phone}))


def _render_turf(request, turf, form):
    """Show turf details, special prices, and the booking form."""
    today = timezone.localdate(timezone=LOCAL_ZONE)
    special_rates = turf.pricingrule_set.filter(is_active=True).filter(
        Q(valid_to__isnull=True) | Q(valid_to__gte=today)
        | Q(valid_to=today - timedelta(days=1), end_time__lt=F("start_time")),
    ).order_by("start_time", "weekday", "pk")[:8]
    return render(request, "customer/catalog_detail.html", {
        "turf": turf, "facility": turf.facility, "booking_form": form,
        "booking_date": today.isoformat(), "special_rates": [
            (rate, "Every day" if rate.weekday is None else day_name[rate.weekday]) for rate in special_rates
        ],
    })


@require_safe
@never_cache
def turf_availability(request, pk):
    """Get the free and busy times for a turf on the chosen day."""
    turf = get_object_or_404(visible_turfs(request.user), pk=pk)
    try:
        day = forms.DateField(input_formats=["%Y-%m-%d"]).clean(request.GET.get("date"))
        slots = daily_slots(turf, day)
    except ValidationError:
        return JsonResponse({"error": "Choose a valid date for this turf."}, status=400)
    return JsonResponse({"slots": slots})


@require_safe
@never_cache
def turf_quote(request, pk):
    """Get the booking price for the chosen turf and times."""
    turf = get_object_or_404(visible_turfs(request.user), pk=pk)
    return booking_quote_response(turf, BookingIntervalForm(request.GET))


@role_required(User.Role.CUSTOMER)
@require_POST
def book(request, pk):
    """Send a booking request for the owner to review."""
    turf = get_object_or_404(visible_turfs(request.user), pk=pk)
    form = CustomerBookingForm(request.POST)
    if form.is_valid():
        try:
            booking = create_booking(actor=request.user, turf=turf, source=Booking.Source.ONLINE, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, "Booking requested. It is pending until the owner confirms it.")
            return redirect("customer:booking_detail", pk=booking.pk)
    return _render_turf(request, turf, form)


@role_required(User.Role.CUSTOMER)
@require_safe
@never_cache
def bookings(request):
    """Show the customer's bookings and count them by status."""
    rows = Booking.objects.filter(customer=request.user).select_related("turf__facility").order_by("-start_at", "-pk")
    return render(request, "customer/bookings.html", {
        "booking_counts": breakdown(rows, "status", Booking.Status.choices),
        "page": Paginator(rows, 24).get_page(request.GET.get("page")),
    })


@role_required(User.Role.CUSTOMER)
@require_safe
@never_cache
def booking_detail(request, pk):
    """Show one of the customer's bookings and how much is left to pay."""
    bookings = with_payment_balances(Booking.objects.select_related("turf__facility").filter(customer=request.user))
    booking = get_object_or_404(bookings, pk=pk)
    return render(request, "customer/bookings.html", {"booking": booking})


@require_safe
def facility_detail(request, pk):
    """Show a facility and the turfs the user can see there."""
    facility = get_object_or_404(
        visible_facilities(request.user).prefetch_related(Prefetch("turf_set", queryset=visible_turfs(request.user))),
        pk=pk,
    )
    return render(request, "customer/catalog_detail.html", {"facility": facility})
