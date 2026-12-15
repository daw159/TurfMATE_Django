from django.db.models import Count, Q
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from accounts.models import User
from core.models import Booking, Turf
from core.services.booking import BLOCKING_STATUSES, eligible_turfs


FEATURED_SPORTS = (
    (Turf.Sport.FOOTBALL, "Football", "⚽", "Book a pitch and bring your team."),
    (Turf.Sport.CRICKET, "Cricket", "🏏", "Make every over count."),
    (Turf.Sport.PADEL, "Padel", "🎾", "Get on court and play."),
)


@require_safe
@never_cache
def home(request):
    """Show the home page. Show upcoming bookings to signed-in customers."""
    if request.user.is_authenticated and request.user.role == User.Role.CUSTOMER:
        bookings = Booking.objects.filter(
            customer=request.user, end_at__gt=timezone.now(), status__in=BLOCKING_STATUSES,
        )
        counts = bookings.aggregate(
            upcoming=Count("pk"), pending=Count("pk", filter=Q(status=Booking.Status.PENDING)),
        )
        turfs = eligible_turfs()
        catalogue = turfs.aggregate(turfs=Count("pk"), sports=Count("sport", distinct=True))
        return render(request, "customer/home.html", {
            "upcoming_bookings": bookings.select_related("turf__facility").order_by("start_at", "pk")[:3],
            "featured_sports": FEATURED_SPORTS,
            "featured_turfs": turfs.select_related("facility").order_by("name", "pk")[:2],
            "customer_stats": (
                ("▦", "Upcoming reservations", counts["upcoming"]),
                ("▧", "Bookable turfs", catalogue["turfs"]),
                ("☆", "Sports in the catalogue", catalogue["sports"]),
                ("◷", "Pending requests", counts["pending"]),
            ),
        })
    return render(request, "index.html", {"featured_sports": FEATURED_SPORTS})
