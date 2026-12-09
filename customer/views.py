from django.core.paginator import Paginator
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe

from core.models import Facility, Turf


def visible_facilities():
    return Facility.objects.filter(
        is_active=True, approval_status=Facility.ApprovalStatus.APPROVED, deleted_at__isnull=True,
    )


def visible_turfs():
    return Turf.objects.filter(
        facility__in=visible_facilities(), status=Turf.Status.ACTIVE, deleted_at__isnull=True,
    ).select_related("facility").order_by("name", "pk")


@require_safe
def browse(request):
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
    query = request.GET.get("q", "").strip()[:100]
    rows = visible_facilities().order_by("name", "pk")
    if query:
        rows = rows.filter(Q(name__icontains=query) | Q(city__icontains=query) | Q(address__icontains=query))
    return render(request, "customer/catalog.html", {
        "page": Paginator(rows, 24).get_page(request.GET.get("page")), "query": query, "facilities": True,
    })


@require_safe
def turf_detail(request, pk):
    turf = get_object_or_404(visible_turfs(), pk=pk)
    return render(request, "customer/catalog_detail.html", {"turf": turf, "facility": turf.facility})


@require_safe
def facility_detail(request, pk):
    facility = get_object_or_404(
        visible_facilities().prefetch_related(Prefetch("turf_set", queryset=visible_turfs())),
        pk=pk,
    )
    return render(request, "customer/catalog_detail.html", {"facility": facility})
