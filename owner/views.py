from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts.models import User
from core.models import Facility, Turf
from core.permissions import role_required

from .forms import FacilityForm, TurfForm


@role_required(User.Role.OWNER)
@require_safe
def dashboard(request):
    facilities = Facility.objects.filter(owner=request.user, deleted_at__isnull=True)
    counts = facilities.aggregate(
        facility_count=Count("pk"),
        pending_count=Count("pk", filter=Q(approval_status=Facility.ApprovalStatus.PENDING)),
        approved_count=Count("pk", filter=Q(approval_status=Facility.ApprovalStatus.APPROVED)),
    )
    counts["turf_count"] = Turf.objects.filter(facility__in=facilities, deleted_at__isnull=True).count()
    return render(request, "owner/dashboard.html", counts)


@role_required(User.Role.OWNER)
@require_safe
def catalog(request, kind):
    archived = request.GET.get("view") == "archived"
    facilities = Facility.objects.filter(owner=request.user)
    if kind == "facilities":
        rows = facilities.filter(deleted_at__isnull=not archived)
    else:
        rows = Turf.objects.filter(facility__in=facilities).select_related("facility")
        if archived:
            rows = rows.filter(deleted_at__isnull=False)
        else:
            rows = rows.filter(deleted_at__isnull=True, facility__deleted_at__isnull=True)
    page = Paginator(rows.order_by("name", "pk"), 24).get_page(request.GET.get("page"))
    return render(request, "owner/catalog_list.html", {
        "kind": kind, "page": page, "archived": archived,
        "create_url": reverse(f"owner:{kind}_create"),
    })


@role_required(User.Role.OWNER)
@require_http_methods(["GET", "POST"])
@transaction.atomic
def edit(request, kind, pk=None):
    is_facility = kind == "facilities"
    facility_rows = Facility.objects.filter(owner=request.user, deleted_at__isnull=True)
    posted = request.method == "POST"
    if posted:
        facility_rows = facility_rows.select_for_update()
    if is_facility:
        instance = get_object_or_404(facility_rows, pk=pk) if pk is not None else Facility(owner=request.user)
        form = FacilityForm(request.POST if posted else None, instance=instance)
    else:
        rows = Turf.objects.filter(
            facility__owner=request.user, facility__deleted_at__isnull=True, deleted_at__isnull=True,
        )
        instance = get_object_or_404(rows.select_for_update() if posted else rows, pk=pk) if pk is not None else None
        form = TurfForm(request.POST if posted else None, instance=instance, facilities=facility_rows)
    if posted and form.is_valid():
        form.save()
        messages.success(request, "Facility saved." if is_facility else "Turf saved.")
        return redirect(f"owner:{kind}")
    return render(request, "owner/catalog_form.html", {
        "kind": kind, "form": form, "editing": pk is not None,
        "list_url": reverse(f"owner:{kind}"),
    })


@role_required(User.Role.OWNER)
@require_POST
@transaction.atomic
def archive(request, kind, pk):
    action = request.POST.get("action")
    if action not in ("archive", "restore"):
        return HttpResponseBadRequest("Choose archive or restore.")
    facilities = Facility.objects.filter(owner=request.user)
    if kind == "facilities":
        item = get_object_or_404(facilities.select_for_update(), pk=pk)
    else:
        item = get_object_or_404(
            Turf.objects.select_for_update().select_related("facility"),
            pk=pk, facility__owner=request.user,
        )
        if item.facility.deleted_at:
            messages.error(request, "Restore the facility before managing its turfs.")
            return redirect("owner:turfs")
    archived = action == "archive"
    if archived != bool(item.deleted_at):
        item.deleted_at = timezone.now() if archived else None
        item.save(update_fields=["deleted_at", "updated_at"])
        messages.success(request, "Archived." if archived else "Restored.")
    return redirect(reverse(f"owner:{kind}") + ("?view=archived" if not archived else ""))
