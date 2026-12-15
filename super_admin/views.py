from datetime import timedelta

from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from accounts.models import User
from core.models import Booking, Facility
from core.permissions import role_required
from core.report_forms import ReportDatesForm
from core.services.finance import ZERO
from core.services.reporting import breakdown, chart, in_period, trend, trend_periods


Status = Facility.ApprovalStatus
DECISIONS = {
    Status.PENDING: (Status.APPROVED, Status.REJECTED),
    Status.APPROVED: (Status.SUSPENDED,),
    Status.REJECTED: (Status.APPROVED,),
    Status.SUSPENDED: (Status.APPROVED, Status.REJECTED),
}


@role_required(User.Role.SUPER_ADMIN)
@require_safe
@never_cache
def dashboard(request):
    """Show site totals, recent facilities, and recent bookings to the admin."""
    users = User.objects.all()
    roles = dict(breakdown(users, "role", User.Role.choices))
    facilities = Facility.objects.filter(deleted_at__isnull=True)
    counts = facilities.aggregate(total=Count("pk"), pending=Count("pk", filter=Q(approval_status=Status.PENDING)))
    bookings = Booking.objects.all()
    booking_counts = bookings.aggregate(total=Count("pk"), pending=Count("pk", filter=Q(status=Booking.Status.PENDING)))
    end = timezone.localdate()
    start = end - timedelta(days=6)
    recent_facilities = facilities.select_related("owner").order_by("-created_at", "-pk")[:7]
    recent_bookings = bookings.select_related("turf__facility").order_by("-created_at", "-pk")[:7]
    return render(request, "super_admin/reports.html", {
        "title": "Super Admin dashboard", "dashboard": True,
        "stats": [("Owners", roles[User.Role.OWNER.label]), ("Customers", roles[User.Role.CUSTOMER.label]),
                  ("Staff", roles[User.Role.STAFF.label]), ("Facilities", counts["total"]),
                  ("Pending facility approvals", counts["pending"]), ("Bookings", booking_counts["total"]),
                  ("Pending bookings", booking_counts["pending"])],
        "tables": [
            ("Recent facilities", ("Facility", "Owner", "Approval status"),
             [(row.name, row.owner.name, row.get_approval_status_display()) for row in recent_facilities]),
            ("Recent bookings", ("Booking", "Facility", "Turf", "Status"),
             [(row.pk, row.turf.facility.name, row.turf.name, row.get_status_display()) for row in recent_bookings]),
        ],
        "charts": [chart("Registrations", trend(in_period(users, "date_joined", start, end), "date_joined",
                                               list(trend_periods(start, end))))],
    })


@role_required(User.Role.SUPER_ADMIN)
@require_safe
@never_cache
def reports(request):
    """Show site reports for users, bookings, and facilities between two dates."""
    data = request.GET.copy()
    start_default, end_default = ReportDatesForm().default_dates(timezone.localdate())
    data.setdefault("start", start_default.isoformat())
    data.setdefault("end", end_default.isoformat())
    form = ReportDatesForm(data)
    context = {"title": "Platform Reports", "form": form}
    template = "super_admin/reports.html"
    if not form.is_valid():
        return render(request, template, context, status=400)

    start, end = form.cleaned_data["start"], form.cleaned_data["end"]
    bookings = in_period(Booking.objects.all(), "created_at", start, end)
    users = in_period(User.objects.all(), "date_joined", start, end)
    facilities = in_period(Facility.objects.filter(deleted_at__isnull=True), "created_at", start, end)
    status_counts = breakdown(bookings, "status", Booking.Status.choices)
    roles = breakdown(users, "role", User.Role.choices)
    approvals = breakdown(facilities, "approval_status", Facility.ApprovalStatus.choices)
    completed = bookings.filter(status=Booking.Status.COMPLETED).aggregate(total=Sum("total_amount", default=ZERO))
    recent_start = max(start, end - timedelta(days=13))
    periods = list(trend_periods(recent_start, end))
    context.update(valid=True, start=start, end=end, completed=completed["total"],
                   stats=[("Bookings created", sum(count for _, count in status_counts)),
                          ("New customers", dict(roles)[User.Role.CUSTOMER.label]),
                          ("New owners", dict(roles)[User.Role.OWNER.label]),
                          ("New facilities", sum(count for _, count in approvals))],
                   tables=[("Booking statuses", ("Status", "Count"), status_counts),
                           ("New user registrations", ("Role", "Count"), roles),
                           ("Facility approval statuses", ("Approval status", "Count"), approvals)],
                   charts=[chart("Bookings", trend(in_period(bookings, "created_at", recent_start, end), "created_at", periods)),
                           chart("Registrations", trend(in_period(users, "date_joined", recent_start, end), "date_joined", periods))])
    return render(request, template, context)


class ReviewForm(forms.Form):
    """Ask the admin for a decision about a facility and a reason when needed."""
    decision = forms.ChoiceField()
    reason = forms.CharField(max_length=1000, required=False, widget=forms.Textarea(attrs={"rows": 3}))
    version = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, facility, **kwargs):
        """Set the allowed choices and remember when the facility was last changed."""
        super().__init__(*args, **kwargs)
        self.fields["decision"].choices = [(status, status.label) for status in DECISIONS[facility.approval_status]]
        self.initial["version"] = facility.updated_at.isoformat()

    def clean(self):
        """Check that the facility is up to date and that the decision has a reason if
        needed."""
        data = super().clean()
        if data.get("version") != self.initial["version"]:
            raise forms.ValidationError("This facility changed since you opened it. Reload it before reviewing.")
        if data.get("decision") in (Status.REJECTED, Status.SUSPENDED) and not data.get("reason"):
            self.add_error("reason", "Enter a reason for this decision.")
        return data


@role_required(User.Role.SUPER_ADMIN)
@require_safe
def facilities(request):
    """Show the admin a list of facilities with search and status filters."""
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
    """Show the review form and save the admin's decision about a facility."""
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
