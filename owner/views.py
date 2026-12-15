from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts.models import User
from core.models import Booking, Facility, Turf
from core.permissions import role_required
from core.services.finance import BOOKED_STATUSES, ZERO
from core.services.pricing import LOCAL_ZONE, quote, replace_schedule, schedule_revision, weekly_rules
from core.services.reporting import breakdown

from .forms import (
    DEFAULT_WEEKEND, SUGGESTED_SLOTS, FacilityForm, PricingPreviewForm, PricingRuleForm,
    PricingScheduleFormSet, PricingSlotFormSet, PricingTurfForm, PricingWeekendForm, TurfForm,
)


@role_required(User.Role.OWNER)
@require_safe
def dashboard(request):
    """Show the owner a summary of their facilities and bookings."""
    facilities = Facility.objects.filter(owner=request.user, deleted_at__isnull=True)
    counts = facilities.aggregate(
        facility_count=Count("pk"),
        pending_count=Count("pk", filter=Q(approval_status=Facility.ApprovalStatus.PENDING)),
        approved_count=Count("pk", filter=Q(approval_status=Facility.ApprovalStatus.APPROVED)),
    )
    counts["turf_count"] = Turf.objects.filter(facility__in=facilities, deleted_at__isnull=True).count()
    bookings = Booking.objects.filter(turf__facility__in=facilities)
    counts["booking_counts"] = breakdown(bookings, "status", Booking.Status.choices)
    counts["booking_value"] = bookings.filter(status__in=BOOKED_STATUSES).aggregate(
        total=Sum("total_amount", default=ZERO),
    )["total"]
    counts["recent_bookings"] = bookings.select_related("turf__facility").order_by("-created_at", "-pk")[:8]
    return render(request, "owner/dashboard.html", counts)


@role_required(User.Role.OWNER)
@require_safe
def catalog(request, kind):
    """Show the owner's facilities or turfs, including saved records in the archive."""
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
    """Show the form and save a new or changed facility or turf."""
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
    """Move a facility or turf into the archive or bring it back."""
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


@role_required(User.Role.OWNER)
@require_http_methods(["GET", "POST"])
def pricing(request, pk=None):
    """Let the owner set turf prices and check the cost for a booking time."""
    turfs = Turf.objects.filter(
        facility__owner=request.user, facility__deleted_at__isnull=True, deleted_at__isnull=True,
    ).select_related("facility")
    turfs = turfs.order_by("facility__name", "name", "pk")
    turf_picker = PricingTurfForm(request.GET if pk is None and "turf" in request.GET else None)
    turf_picker.fields["turf"].queryset = turfs
    if pk is None:
        if request.method == "POST":
            return HttpResponseBadRequest("Select a turf before submitting pricing.")
        if turf_picker.is_bound:
            if not turf_picker.is_valid():
                raise Http404("Turf not found.")
            return redirect("owner:pricing_schedule", pk=turf_picker.cleaned_data["turf"].pk)
        turf = turfs.first()
        if turf is None:
            return render(request, "owner/pricing.html", {"kind": "pricing"})
        pk = turf.pk
    else:
        turf = get_object_or_404(turfs, pk=pk)
    turf_picker.initial["turf"] = pk

    rules = list(turf.pricingrule_set.order_by("weekday", "start_time", "pk"))
    initial = [{field: getattr(rule, field) for field in PricingRuleForm.Meta.fields} for rule in rules]
    action = request.POST.get("action")
    if request.method == "POST" and action not in ("save", "save_weekly", "preview"):
        return HttpResponseBadRequest("Choose save or preview.")

    saving = action == "save"
    saving_weekly = action == "save_weekly"
    schedule = PricingScheduleFormSet(request.POST if saving else None, initial=initial, prefix="rules")
    slots = PricingSlotFormSet(request.POST if saving_weekly else None, initial=SUGGESTED_SLOTS, prefix="slots")
    weekend = PricingWeekendForm(request.POST if saving_weekly else None,
                                 initial={"weekend_days": DEFAULT_WEEKEND})
    preview = PricingPreviewForm(request.POST if action == "preview" else None, prefix="preview")
    current_revision = schedule_revision(rules)
    revision = request.POST.get("revision", "") if saving else current_revision
    weekly_revision = request.POST.get("revision", "") if saving_weekly else current_revision
    schedule_errors = []
    weekly_errors = []
    result = None
    if saving and schedule.is_valid():
        if schedule.initial_form_count() != len(initial) or schedule.total_form_count() < len(initial):
            schedule_errors = ["The submitted schedule does not match the saved schedule. Reload before saving again."]
        else:
            proposed = [form.save(commit=False) for form in schedule.forms
                        if form.cleaned_data and not form.cleaned_data.get("DELETE")]
            try:
                with transaction.atomic():
                    turf = get_object_or_404(turfs.select_for_update(), pk=pk)
                    replace_schedule(turf, proposed, expected_revision=revision)
            except ValidationError as error:
                schedule_errors = error.messages
            else:
                messages.success(request, "Pricing schedule saved.")
                return redirect("owner:pricing_schedule", pk=pk)
    elif saving_weekly:
        slots_valid = slots.is_valid()
        if weekend.is_valid() and slots_valid:
            selected_slots = [form.cleaned_data for form in slots.forms
                              if form.cleaned_data and not form.cleaned_data.get("DELETE")]
            if not selected_slots:
                weekly_errors = ["Enter rates for at least one time slot."]
            else:
                try:
                    with transaction.atomic():
                        turf = get_object_or_404(turfs.select_for_update(), pk=pk)
                        replace_schedule(
                            turf, weekly_rules(selected_slots, weekend.cleaned_data["weekend_days"]),
                            expected_revision=weekly_revision, preserve_existing=True,
                        )
                except ValidationError as error:
                    weekly_errors = error.messages
                else:
                    messages.success(request, "Pricing schedule saved.")
                    return redirect("owner:pricing_schedule", pk=pk)
    elif action == "preview":
        with timezone.override(LOCAL_ZONE):
            if preview.is_valid():
                try:
                    result = quote(turf, **preview.cleaned_data)
                except ValidationError as error:
                    preview.add_error(None, error)

    return render(request, "owner/pricing.html", {
        "kind": "pricing", "turf": turf, "turf_picker": turf_picker,
        "schedule": schedule, "preview": preview,
        "result": result, "revision": revision, "schedule_errors": schedule_errors,
        "slots": slots, "weekend": weekend, "weekly_revision": weekly_revision, "weekly_errors": weekly_errors,
        "weekly_description": "Save time slots as individual rules. Existing rules are preserved.",
    })
