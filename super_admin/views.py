from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_safe

from accounts.models import User
from core.models import Facility
from core.permissions import role_required


Status = Facility.ApprovalStatus
DECISIONS = {
    Status.PENDING: (Status.APPROVED, Status.REJECTED),
    Status.APPROVED: (Status.SUSPENDED,),
    Status.REJECTED: (Status.APPROVED,),
    Status.SUSPENDED: (Status.APPROVED, Status.REJECTED),
}


class ReviewForm(forms.Form):
    decision = forms.ChoiceField()
    reason = forms.CharField(max_length=1000, required=False, widget=forms.Textarea(attrs={"rows": 3}))
    version = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, facility, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["decision"].choices = [(status, status.label) for status in DECISIONS[facility.approval_status]]
        self.initial["version"] = facility.updated_at.isoformat()

    def clean(self):
        data = super().clean()
        if data.get("version") != self.initial["version"]:
            raise forms.ValidationError("This facility changed since you opened it. Reload it before reviewing.")
        if data.get("decision") in (Status.REJECTED, Status.SUSPENDED) and not data.get("reason"):
            self.add_error("reason", "Enter a reason for this decision.")
        return data


@role_required(User.Role.SUPER_ADMIN)
@require_safe
def facilities(request):
    rows = Facility.objects.filter(deleted_at__isnull=True).select_related("owner", "reviewer")
    status = request.GET.get("status", "")
    query = request.GET.get("q", "").strip()[:100]
    if status:
        rows = rows.filter(approval_status=status)
    if query:
        rows = rows.filter(Q(name__icontains=query) | Q(city__icontains=query) | Q(owner__name__icontains=query))
    return render(request, "super_admin/facilities.html", {
        "page": Paginator(rows.order_by("-created_at", "-pk"), 24).get_page(request.GET.get("page")),
        "statuses": Status.choices, "status": status, "query": query,
    })


@role_required(User.Role.SUPER_ADMIN)
@require_http_methods(["GET", "POST"])
@transaction.atomic
def review(request, pk):
    rows = Facility.objects.filter(deleted_at__isnull=True)
    posted = request.method == "POST"
    facility = get_object_or_404(rows.select_for_update() if posted else rows, pk=pk)
    form = ReviewForm(request.POST if posted else None, facility=facility)
    if posted and form.is_valid():
        facility.approval_status = form.cleaned_data["decision"]
        facility.review_reason = form.cleaned_data["reason"]
        facility.reviewer = request.user
        facility.reviewed_at = timezone.now()
        facility.save(update_fields=["approval_status", "review_reason", "reviewer", "reviewed_at", "updated_at"])
        messages.success(request, f"Facility {facility.get_approval_status_display().lower()}.")
        return redirect("super_admin:facilities")
    return render(request, "super_admin/review.html", {"facility": facility, "form": form})
