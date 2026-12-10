from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from accounts.models import User
from core.models import Booking
from core.services.booking import BLOCKING_STATUSES


@require_safe
@never_cache
def home(request):
    if request.user.is_authenticated and request.user.role == User.Role.CUSTOMER:
        bookings = Booking.objects.filter(
            customer=request.user, end_at__gt=timezone.now(), status__in=BLOCKING_STATUSES,
        ).select_related("turf__facility").order_by("start_at", "pk")[:3]
        return render(request, "customer/home.html", {"upcoming_bookings": bookings})
    return render(request, "index.html")
