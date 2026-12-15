from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Case, Q, Value, When
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path
from django.views.decorators.http import require_http_methods, require_safe

from accounts.models import User
from core.inventory_forms import InventoryFilter, ItemForm, MovementForm
from core.models import InventoryTransaction
from core.permissions import role_required
from core.services import inventory

def _items(actor):
    """Find the stock items the user can see and mark their stock status."""
    items = inventory.inventory_items(actor).select_related("facility").annotate(
        stock_status=Case(
            When(is_active=False, then=Value("inactive")),
            When(quantity=0, then=Value("out")),
            When(inventory.LOW_STOCK, then=Value("low")),
            default=Value("in"),
        ),
    )
    if actor.role == User.Role.STAFF:
        items = items.defer("cost_per_unit")
    return items


def _filter(request):
    """Find stock items that match the search, facility, and item type."""
    items = _items(request.user)
    facilities = inventory.inventory_facilities(request.user).order_by("name", "pk")
    categories = items.exclude(category="").order_by("category").values_list("category", flat=True).distinct()
    filters = InventoryFilter(request.GET, facilities=facilities, categories=categories)
    filters.is_valid()
    facility = filters.cleaned_data.get("facility")
    category = filters.cleaned_data.get("category")
    search = filters.cleaned_data.get("q")
    if facility:
        items = items.filter(facility=facility)
    if category:
        items = items.filter(category=category)
    if search:
        items = items.filter(Q(name__icontains=search) | Q(category__icontains=search) | Q(facility__name__icontains=search))
    return items, facilities, filters


def _stock_filter(items, filters):
    """Keep items that match the chosen stock and activity status."""
    activity = filters.cleaned_data.get("activity")
    if activity:
        items = items.filter(is_active=activity == "active")
    status = filters.cleaned_data.get("stock")
    if status == "low":
        return items.filter(inventory.LOW_STOCK)
    if status:
        return items.filter(stock_status=status)
    return items


def _movements(request, items):
    """Get one page of stock changes, with the newest changes first."""
    movements = InventoryTransaction.objects.filter(item__in=items).select_related(
        "item__facility", "created_by",
    ).order_by("-created_at", "-pk")
    if request.user.role == User.Role.STAFF:
        movements = movements.defer("unit_cost", "item__cost_per_unit")
    return Paginator(movements, 25).get_page(request.GET.get("page"))


def _render(request, template, **context):
    """Show an inventory page with the right layout for the user's role."""
    return render(request, f"inventory/{template}.html", {
        "kind": "inventory", "section_tab": "inventory", "page_title": "Inventory",
        "owner": request.user.role == User.Role.OWNER, **context,
    })


def _detail_redirect(request, item):
    """Send the user to this item's details page."""
    return redirect(f"{request.resolver_match.namespace}:inventory_detail", pk=item.pk)


def _validation_errors(form, error):
    """Put each error on the form or next to the right field."""
    for field, errors in error.message_dict.items() if hasattr(error, "error_dict") else [(None, error.messages)]:
        form.add_error(field if field in form.fields else None, errors)


@require_safe
def dashboard(request):
    """Show stock totals and a list of items, with low stock first."""
    items, facilities, filters = _filter(request)
    stats, totals = inventory.inventory_statistics(items, include_cost=request.user.role == User.Role.OWNER)
    rows = _stock_filter(items, filters).order_by(
        Case(When(inventory.LOW_STOCK, then=Value(0)), default=Value(1)), "name", "pk",
    )
    return _render(request, "dashboard", stats=stats, totals=totals, filters=filters, can_add=facilities.exists(),
                   page=Paginator(rows, 20).get_page(request.GET.get("page")))


@require_safe
def history(request):
    """Show past stock changes for items that match the filters."""
    items, _, filters = _filter(request)
    return _render(request, "history", section_tab="stock", page_title="Stock Transactions",
                   filters=filters, page=_movements(request, _stock_filter(items, filters)))


@require_safe
def detail(request, pk):
    """Show one stock item and its past stock changes."""
    items = _items(request.user).filter(pk=pk)
    item = get_object_or_404(items)
    return _render(request, "detail", item=item, page=_movements(request, items))


@require_http_methods(["GET", "POST"])
def edit(request, pk=None):
    """Show the form and save a new or changed stock item."""
    facilities = inventory.inventory_facilities(request.user).order_by("name", "pk")
    item = get_object_or_404(_items(request.user), pk=pk) if pk is not None else None
    if item is None and not facilities.exists():
        raise PermissionDenied
    form = ItemForm(request.POST if request.method == "POST" else None, actor=request.user,
                    facilities=facilities, instance=item)
    if request.method == "POST" and form.is_valid():
        facility = form.cleaned_data.get("facility")
        try:
            saved = inventory.save_item(actor=request.user, details=form.cleaned_data, item_id=pk,
                                        facility_id=facility.pk if facility else None)
        except ValidationError as error:
            _validation_errors(form, error)
        else:
            messages.success(request, "Inventory item updated." if pk is not None else "Inventory item added.")
            return _detail_redirect(request, saved)
    return _render(request, "form", item=item, form=form, heading="Edit item" if item else "Add item",
                   submit_label="Save item" if item else "Create item")


@require_http_methods(["GET", "POST"])
def stock(request, pk):
    """Show the stock form and record changes to the amount on hand."""
    item = get_object_or_404(_items(request.user), pk=pk, is_active=True)
    form = MovementForm(request.POST if request.method == "POST" else None, actor=request.user)
    if request.method == "POST" and form.is_valid():
        try:
            inventory.record_movement(actor=request.user, item_id=pk, **form.movement())
        except ValidationError as error:
            _validation_errors(form, error)
            item = get_object_or_404(_items(request.user), pk=pk)
        else:
            messages.success(request, "Stock movement recorded.")
            return _detail_redirect(request, item)
    return _render(request, "form", form=form, item=item, heading="Stock adjustment",
                   submit_label="Confirm stock movement", stock=True)


@require_http_methods(["GET", "POST"])
def activation(request, pk, active):
    """Ask the owner to confirm before turning a stock item on or off."""
    item = get_object_or_404(_items(request.user), pk=pk)
    if request.method == "POST":
        inventory.set_item_active(actor=request.user, item_id=pk, active=active)
        messages.success(request, "Inventory item activated." if active else "Inventory item deactivated.")
        return _detail_redirect(request, item)
    return _render(request, "activation", item=item, active=active)


def inventory_patterns(role):
    """Set up the inventory page links for this role."""
    guard = role_required(role)
    patterns = [
        path("inventory/", guard(dashboard), name="inventory"),
        path("inventory/new/", guard(edit), name="inventory_create"),
        path("inventory/history/", guard(history), name="inventory_history"),
        path("inventory/<int:pk>/", guard(detail), name="inventory_detail"),
        path("inventory/<int:pk>/edit/", guard(edit), name="inventory_edit"),
        path("inventory/<int:pk>/stock/", guard(stock), name="inventory_stock"),
    ]
    if role == User.Role.OWNER:
        patterns += [
            path("inventory/<int:pk>/activate/", guard(activation), {"active": True}, name="inventory_activate"),
            path("inventory/<int:pk>/deactivate/", guard(activation), {"active": False}, name="inventory_deactivate"),
        ]
    return patterns
