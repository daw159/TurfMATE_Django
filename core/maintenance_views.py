from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts.models import User
from core.maintenance_forms import CompletionForm, MaintenanceFilter, MaintenanceForm
from core.models import Turf
from core.permissions import role_required
from core.services import maintenance


def _render(request, template, **context):
    """Show a maintenance page with the right layout for the user's role."""
    return render(request, f"inventory/maintenance_{template}.html", {
        "kind": "maintenance", "section_tab": "maintenance", "page_title": "Maintenance",
        "owner": request.user.role == User.Role.OWNER, **context,
    })


def _records(request):
    """Find the maintenance records the user can see."""
    return maintenance.maintenance_records(request.user).select_related("turf__facility", "created_by")


def _choices(request):
    """Get the facilities and turfs the user can choose."""
    facilities = maintenance.maintenance_facilities(request.user).order_by("name", "pk")
    turfs = Turf.objects.filter(facility__in=facilities).select_related("facility").order_by(
        "facility__name", "name", "pk",
    )
    return facilities, turfs


def _validation_errors(form, error):
    """Put each error on the form or next to the right field."""
    errors = error.message_dict if hasattr(error, "error_dict") else {None: error.messages}
    for field, messages in errors.items():
        form.add_error(field if field in form.fields else None, messages)


def _detail(request, record, *, completion=None):
    """Show a maintenance job and the actions the user can take."""
    actions = maintenance.TRANSITIONS.get(record.status, ())
    if maintenance.Status.COMPLETED in actions and completion is None:
        completion = CompletionForm(initial={"end_at": record.end_at})
    return _render(request, "detail", record=record, completion=completion, actions=actions)


@require_safe
def dashboard(request):
    """Show the maintenance jobs and let the user narrow down the list."""
    facilities, turfs = _choices(request)
    filters = MaintenanceFilter(request.GET, facilities=facilities, turfs=turfs)
    records = _records(request)
    if filters.is_valid():
        records = filters.apply(records)
    page = Paginator(records.order_by("-start_at", "-pk"), 25).get_page(request.GET.get("page"))
    return _render(request, "dashboard", filters=filters, page=page, can_add=turfs.filter(deleted_at=None).exists(),
                   stats=maintenance.maintenance_statistics(records))


@require_safe
def detail(request, pk):
    """Open one maintenance job the user can see."""
    return _detail(request, get_object_or_404(_records(request), pk=pk))


@require_http_methods(["GET", "POST"])
def edit(request, pk=None):
    """Show the form and save a new or changed maintenance job."""
    record = get_object_or_404(_records(request), pk=pk) if pk is not None else None
    if record and record.status not in maintenance.BLOCKING_STATUSES:
        raise Http404
    facilities, turfs = _choices(request)
    turfs = turfs.filter(deleted_at__isnull=True)
    if not turfs.exists():
        raise Http404
    original_turf_id = record.turf_id if record else None
    form = MaintenanceForm(
        request.POST if request.method == "POST" else None, actor=request.user,
        facilities=facilities, turfs=turfs, instance=record,
    )
    if request.method == "POST" and form.is_valid():
        fields = form.cleaned_data
        try:
            saved = maintenance.save_maintenance(
                actor=request.user, turf_id=fields["turf"].pk, description=fields["description"],
                start_at=fields["start_at"], end_at=fields["end_at"], cost=fields.get("cost"),
                record_id=pk, original_turf_id=original_turf_id,
            )
        except ValidationError as error:
            _validation_errors(form, error)
        else:
            messages.success(request, "Maintenance updated." if record else "Maintenance scheduled.")
            return redirect(f"{request.resolver_match.namespace}:maintenance_detail", pk=saved.pk)
    return _render(request, "form", form=form, record=record,
                   heading="Edit maintenance" if record else "Schedule maintenance")


@require_POST
def status(request, pk, target):
    """Change a job's status. Use the given end time when marking the job done."""
    record = get_object_or_404(_records(request), pk=pk)
    if target == maintenance.Status.COMPLETED:
        completion = CompletionForm(request.POST)
        if not completion.is_valid():
            return _detail(request, record, completion=completion)
        end_at = completion.cleaned_data["end_at"]
    else:
        completion, end_at = None, None
    try:
        maintenance.change_maintenance_status(actor=request.user, record=record, status=target, end_at=end_at)
    except ValidationError as error:
        if completion is not None:
            _validation_errors(completion, error)
            return _detail(request, record, completion=completion)
        messages.error(request, " ".join(error.messages))
    else:
        messages.success(request, f"Maintenance marked {maintenance.Status(target).label.lower()}.")
    return redirect(f"{request.resolver_match.namespace}:maintenance_detail", pk=pk)


def maintenance_patterns(role):
    """Set up the maintenance page links for this role."""
    guard = role_required(role)
    return [
        path("maintenance/", guard(dashboard), name="maintenance"),
        path("maintenance/new/", guard(edit), name="maintenance_create"),
        path("maintenance/<int:pk>/", guard(detail), name="maintenance_detail"),
        path("maintenance/<int:pk>/edit/", guard(edit), name="maintenance_edit"),
        path("maintenance/<int:pk>/status/<str:target>/", guard(status), name="maintenance_status"),
    ]
