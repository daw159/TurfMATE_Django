from django.shortcuts import render
from django.views.decorators.http import require_safe

from accounts.models import User
from core.permissions import role_required
from core.services.inventory import inventory_items, inventory_statistics
from core.services.maintenance import maintenance_records, maintenance_statistics


@role_required(User.Role.OWNER)
@require_safe
def overview(request):
    stock, totals = inventory_statistics(inventory_items(request.user), include_cost=True)
    repairs = maintenance_statistics(maintenance_records(request.user))
    return render(request, "inventory/overview.html", {
        "kind": "inventory", "section_tab": "overview", "page_title": "Expenses & Inventory",
        "owner": True, "stock": stock, "totals": totals, "repairs": repairs,
    })


@role_required(User.Role.OWNER)
@require_safe
def expenses(request):
    return render(request, "inventory/expenses.html", {
        "kind": "inventory", "section_tab": "expenses", "page_title": "Expenses", "owner": True,
    })
