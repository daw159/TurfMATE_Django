from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from accounts.models import User
from core.models import Facility
from core.permissions import role_required


STATUS_CHOICES = [("", "All"), ("active", "Active"), ("inactive", "Inactive")]


class AccountFilters(forms.Form):
    q = forms.CharField(
        label="Search by name, email or phone", max_length=100, required=False,
        widget=forms.TextInput(attrs={"type": "search", "placeholder": "Search accounts"}),
    )
    status = forms.ChoiceField(label="Account status", choices=STATUS_CHOICES, required=False)
    role = forms.ChoiceField(choices=[("", "All"), *User.Role.choices], required=False)

    def __init__(self, *args, owners_only, **kwargs):
        super().__init__(*args, **kwargs)
        if owners_only:
            self.fields.pop("role")


@role_required(User.Role.SUPER_ADMIN)
@require_safe
@never_cache
def accounts(request, owners_only=False):
    filters = AccountFilters(request.GET, owners_only=owners_only, label_suffix="")
    filters.is_valid()
    query = filters.cleaned_data.get("q")
    account_status = filters.cleaned_data.get("status")
    role = filters.cleaned_data.get("role")
    rows = User.objects.all()
    if owners_only:
        current_facilities = Q(facilities__deleted_at__isnull=True)
        rows = rows.filter(role=User.Role.OWNER).annotate(
            facility_count=Count("facilities", filter=current_facilities),
            approved_count=Count(
                "facilities",
                filter=current_facilities & Q(facilities__approval_status=Facility.ApprovalStatus.APPROVED),
            ),
        )
    elif role:
        rows = rows.filter(role=role)
    if query:
        rows = rows.filter(Q(name__icontains=query) | Q(email__icontains=query) | Q(phone__icontains=query))
    if account_status:
        rows = rows.filter(is_active=account_status == "active")

    return render(request, "super_admin/accounts.html", {
        "title": "Owner Management" if owners_only else "User Management",
        "owners_only": owners_only,
        "listing_url": "super_admin:owners" if owners_only else "super_admin:users",
        "status_url": "super_admin:owner_status" if owners_only else "super_admin:user_status",
        "filters": filters,
        "has_filters": bool(query or account_status or role),
        "page": Paginator(rows.order_by("-date_joined", "-pk"), 25).get_page(request.GET.get("page")),
    })


@role_required(User.Role.SUPER_ADMIN)
@require_POST
@transaction.atomic
def account_status(request, pk, owners_only=False):
    status = request.POST.get("status")
    if status not in ("active", "inactive"):
        return HttpResponseBadRequest("Select a valid account status.")

    account = get_object_or_404(User.objects.select_for_update(), pk=pk)
    if account.pk == request.user.pk or account.role == User.Role.SUPER_ADMIN or account.is_superuser:
        raise PermissionDenied
    if owners_only and account.role != User.Role.OWNER:
        raise PermissionDenied

    active = status == "active"
    if account.is_active != active:
        account.is_active = active
        account.save(update_fields=["is_active"])
        messages.success(request, f"{account.name}'s account was {'activated' if active else 'deactivated'}.")
    else:
        messages.info(request, f"{account.name}'s account is already {status}.")

    listing_url = reverse("super_admin:owners" if owners_only else "super_admin:users", query=request.GET)
    return redirect(listing_url)
