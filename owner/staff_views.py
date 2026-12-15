from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Count, Prefetch, Q
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts.models import User
from core.permissions import role_required
from core.services.staff import owner_assignments, owner_staff, save_staff, set_staff_access, shared_staff

from .staff_forms import StaffCreateForm, StaffEditForm, StaffFilterForm


def _staff_rows(owner):
    """Find the owner's staff and the facilities they work at."""
    return owner_staff(owner).prefetch_related(Prefetch(
        "assignments", queryset=owner_assignments(owner).select_related("facility").order_by("facility__name"),
        to_attr="team_assignments",
    ))


@role_required(User.Role.OWNER)
@require_safe
@never_cache
def team(request):
    """Show the owner's staff list and let the owner search or narrow it down."""
    filters = StaffFilterForm(request.GET or None, owner=request.user)
    rows = _staff_rows(request.user).order_by("name", "pk")
    active = Q(is_active=True, has_access=True)
    totals = rows.aggregate(total=Count("pk"), active=Count("pk", filter=active))
    if filters.is_valid():
        criteria = filters.cleaned_data
        if criteria["q"]:
            term = criteria["q"]
            rows = rows.filter(Q(name__icontains=term) | Q(email__icontains=term) | Q(phone__icontains=term))
        if criteria["facility"]:
            rows = rows.filter(pk__in=owner_assignments(request.user).filter(
                facility=criteria["facility"],
            ).values("staff_id"))
        if criteria["status"] in ("active", "inactive"):
            rows = rows.filter(active if criteria["status"] == "active" else ~active)
    elif filters.is_bound:
        rows = rows.none()
    return render(request, "owner/staff_list.html", {
        "kind": "staff", "filters": filters, "selected_status": filters["status"].value() or "all",
        "stats": (("all", "Total Staff", totals["total"]), ("active", "Active Staff", totals["active"]),
                  ("inactive", "Inactive Staff", totals["total"] - totals["active"])),
        "page": Paginator(rows, 24).get_page(request.GET.get("page")),
    })


@role_required(User.Role.OWNER)
@require_safe
@never_cache
def detail(request, pk):
    """Show a staff member and the facilities they work at."""
    member = get_object_or_404(_staff_rows(request.user), pk=pk)
    return render(request, "owner/staff_detail.html", {"kind": "staff", "member": member})


@role_required(User.Role.OWNER)
@require_http_methods(["GET", "POST"])
@never_cache
def edit(request, pk=None):
    """Show the form to add staff or change their details and facility access."""
    member = get_object_or_404(_staff_rows(request.user), pk=pk) if pk is not None else None
    data = request.POST if request.method == "POST" else None
    shared = bool(member and shared_staff(request.user, member))
    if member:
        form = StaffEditForm(data, owner=request.user, instance=member, shared=shared, initial={
            "facilities": [item.facility_id for item in member.team_assignments if item.is_active],
        })
    else:
        form = StaffCreateForm(data, owner=request.user)

    if form.is_valid():
        values = form.cleaned_data
        try:
            saved = save_staff(
                owner=request.user, member=member, facility_ids=[row.pk for row in values["facilities"]],
                name=values["name"], email=values["email"], phone=values["phone"],
                password=values.get("password1"),
            )
        except ValidationError as error:
            form.add_error(None, error)
        except IntegrityError:
            form.add_error("email", "This email is already used or could not be saved.")
        else:
            messages.success(request, "Staff details saved." if member else
                             "Staff account created. Share the temporary password privately.")
            return redirect("owner:staff_detail", pk=saved.pk)
    return render(request, "owner/staff_form.html", {"kind": "staff", "form": form, "member": member, "shared": shared})


@role_required(User.Role.OWNER)
@require_POST
def access(request, pk):
    """Turn a staff member's access to the owner's facilities on or off."""
    member = get_object_or_404(owner_staff(request.user), pk=pk)
    action = request.POST.get("action")
    if action not in ("enable", "disable"):
        return HttpResponseBadRequest("Choose enable or disable.")
    try:
        set_staff_access(owner=request.user, member=member, active=action == "enable")
    except ValidationError as error:
        messages.error(request, error.messages[0])
    else:
        messages.success(request, "Facility access enabled." if action == "enable" else "Facility access disabled.")
    return redirect("owner:staff_detail", pk=pk)
