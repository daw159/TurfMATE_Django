from datetime import date, datetime, time, timedelta

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from accounts.models import User
from core.models import Booking, Payment
from core.permissions import role_required
from core.services import finance
from core.services.inventory import inventory_items, inventory_statistics
from core.services.maintenance import maintenance_records, maintenance_statistics
from core.services.pricing import LOCAL_ZONE

from .finance_forms import EXPENSE_CATEGORIES, ExpenseFilter, ExpenseForm, FinanceFilter
from .finance_submissions import submission_token, submit_once


owner_required = role_required(User.Role.OWNER)


def _render(request, template, tab, title, **context):
    """Show an owner's expenses or inventory page with its title and tab."""
    return render(request, f"inventory/{template}.html", {
        "kind": "inventory", "section_tab": tab, "page_title": title, "owner": True, **context,
    })


def _filter_data(request):
    """Use this month so far unless the owner picks other dates."""
    today = timezone.localdate()
    return {"date_from": today.replace(day=1), "date_to": today, **request.GET.dict()}


def _period(rows, field, criteria, *, timed=False):
    """Keep records that fall between the chosen dates."""
    start, end = criteria.get("date_from"), criteria.get("date_to")
    if timed:
        if start and start > date.min:
            rows = rows.filter(**{f"{field}__gte": datetime.combine(start, time.min, tzinfo=LOCAL_ZONE)})
        if end and end < date.max:
            rows = rows.filter(**{f"{field}__lt": datetime.combine(end + timedelta(days=1), time.min, tzinfo=LOCAL_ZONE)})
    else:
        if start:
            rows = rows.filter(**{f"{field}__gte": start})
        if end:
            rows = rows.filter(**{f"{field}__lte": end})
    return rows


@owner_required
@require_safe
@never_cache
def overview(request):
    """Show the owner a summary of bookings, payments, costs, stock, and repairs."""
    facilities = finance.owner_facilities(request.user).filter(deleted_at__isnull=True)
    filters = FinanceFilter(_filter_data(request), facilities=facilities)
    if filters.is_valid():
        criteria = filters.cleaned_data
        if criteria["facility"]:
            facilities = facilities.filter(pk=criteria["facility"].pk)
    else:
        criteria, facilities = {}, facilities.none()
    stock, totals = inventory_statistics(inventory_items(request.user).filter(facility__in=facilities), include_cost=True)
    repairs = maintenance_statistics(maintenance_records(request.user).filter(turf__facility__in=facilities))
    bookings = Booking.objects.filter(turf__facility__in=facilities)
    payments = _period(Payment.objects.filter(booking__in=bookings), "paid_at", criteria, timed=True)
    expenses = _period(finance.owner_expenses(request.user).filter(facility__in=facilities), "expense_date", criteria)
    figures = finance.overview_statistics(_period(bookings, "start_at", criteria, timed=True), payments, expenses)
    maintenance_expenses = expenses.filter(category__iexact="Maintenance").aggregate(
        total=Sum("amount", default=finance.ZERO),
    )["total"]
    return _render(
        request, "overview", "overview", "Expenses & Inventory", filters=filters,
        stock=stock, totals=totals, repairs=repairs, figures=figures, maintenance_expenses=maintenance_expenses,
        categories=expenses.values("category").annotate(total=Sum("amount")).order_by("-total", "category"),
        recent_expenses=expenses.select_related("facility").order_by("-expense_date", "-pk")[:6],
        recent_payments=payments.select_related("booking__turf__facility").order_by("-paid_at", "-pk")[:6],
    )


@owner_required
@require_safe
@never_cache
def expenses(request):
    """Show the owner's costs and let them search or narrow down the list."""
    facilities = finance.owner_facilities(request.user)
    owned = finance.owner_expenses(request.user)
    categories = owned.order_by("category").values_list("category", flat=True).distinct()
    filters = ExpenseFilter(_filter_data(request), facilities=facilities, categories=categories)
    if filters.is_valid():
        criteria = filters.cleaned_data
        if criteria["facility"]:
            owned = owned.filter(facility=criteria["facility"])
        if criteria["category"]:
            owned = owned.filter(category=criteria["category"])
        if criteria["q"]:
            search = criteria["q"]
            owned = owned.filter(Q(description__icontains=search) | Q(category__icontains=search)
                                 | Q(facility__name__icontains=search))
        owned = _period(owned, "expense_date", criteria)
    else:
        owned = owned.none()
    rows = owned.select_related("facility").order_by("-expense_date", "-pk")
    return _render(
        request, "expenses", "expenses", "Expenses", filters=filters, stats=finance.expense_statistics(owned),
        page=Paginator(rows, 25).get_page(request.GET.get("page")),
        can_add=facilities.filter(deleted_at__isnull=True).exists(),
    )


@owner_required
@require_safe
@never_cache
def expense_detail(request, pk):
    """Show the details of one expense that belongs to the owner."""
    expense = get_object_or_404(finance.owner_expenses(request.user).select_related("facility", "created_by"), pk=pk)
    return _render(request, "expense_detail", "expenses", "Expense details", expense=expense)


@owner_required
@require_http_methods(["GET", "POST"])
@never_cache
def expense_edit(request, pk=None):
    """Show the form and save a new or changed expense."""
    expenses = finance.owner_expenses(request.user)
    expense = get_object_or_404(expenses, pk=pk) if pk is not None else None
    allowed = finance.owner_facilities(request.user)
    facilities = allowed.filter(Q(deleted_at__isnull=True) | Q(pk=expense.facility_id if expense else None))
    action = f"expense:{pk or 'new'}"
    form = ExpenseForm(
        request.POST if request.method == "POST" else None, facilities=facilities, instance=expense,
        initial={"submission": submission_token(request.user, action)},
    )
    if form.is_valid():
        values = form.cleaned_data
        try:
            saved_pk = submit_once(
                actor=request.user, action=action, token=values["submission"],
                save=lambda: finance.save_expense(
                    actor=request.user, expense_id=pk, facility_id=values["facility"].pk,
                    category=values["category"], description=values["description"], amount=values["amount"],
                    expense_date=values["expense_date"],
                ),
            )
        except ValidationError as error:
            field_errors = error.message_dict if hasattr(error, "error_dict") else {None: error.messages}
            for field, errors in field_errors.items():
                form.add_error(field if field in form.fields else None, errors)
            if not hasattr(error, "error_dict"):
                form.data = form.data.copy()
                form.data["submission"] = submission_token(request.user, action)
        else:
            messages.success(request, "Expense updated." if pk else "Expense recorded.")
            return redirect("owner:expense_detail", pk=saved_pk)
    return _render(request, "expense_form", "expenses", "Edit Expense" if pk else "Add Expense",
                   form=form, expense=expense, categories=EXPENSE_CATEGORIES)
