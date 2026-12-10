from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections, connections
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core.models import Facility, InventoryItem, InventoryTransaction, StaffAssignment
from core.services import inventory


def make_user(name, role):
    username = name.lower().replace(" ", "-")
    return User.objects.create_user(f"{username}@inventory.test", name=name, role=role)


def make_facility(owner, name):
    return Facility.objects.create(owner=owner, name=name, address="Test Road", approval_status="approved")


class InventoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user("Venue Owner", User.Role.OWNER)
        cls.other = make_user("Other Owner", User.Role.OWNER)
        cls.staff = make_user("Assigned Staff", User.Role.STAFF)
        cls.facility = make_facility(cls.owner, "North Arena")
        cls.second = make_facility(cls.owner, "South Arena")
        cls.foreign = make_facility(cls.other, "Other Arena")
        cls.assignment = StaffAssignment.objects.create(
            facility=cls.facility, staff=cls.staff, assigned_by=cls.owner,
        )
        cls.item = InventoryItem.objects.create(
            facility=cls.facility, name="Cricket balls", category="Equipment", unit="pieces",
            reorder_level=3, quantity=5, cost_per_unit=Decimal("56.75"),
        )
        cls.unassigned = InventoryItem.objects.create(
            facility=cls.second, name="Training cones", category="Training", unit="pieces", quantity=2, reorder_level=2,
        )
        cls.secret = InventoryItem.objects.create(facility=cls.foreign, name="Other stock", unit="sets")

    def setUp(self):
        self.client.force_login(self.owner)

    def url(self, name="", item=None, role="owner"):
        return reverse(f"{role}:inventory{name}", args=[item.pk] if item else [])

    def test_create_and_edit_item_with_allowlisted_fields(self):
        result = self.client.post(self.url("_create"), {
            "facility": self.facility.pk, "name": "Practice bibs", "category": "Equipment",
            "unit": "pieces", "reorder_level": 4, "cost_per_unit": "15.50", "quantity": 25,
        })
        item = InventoryItem.objects.get(name="Practice bibs")
        self.assertRedirects(result, self.url("_detail", item))
        self.assertEqual(item.quantity, 0)
        self.assertEqual(item.cost_per_unit, Decimal("15.50"))
        result = self.client.post(self.url("_edit", item), {
            "facility": self.second.pk, "name": "Match bibs", "category": "", "unit": "sets",
            "reorder_level": 5, "cost_per_unit": "", "is_active": False, "quantity": 10,
        })
        self.assertRedirects(result, self.url("_detail", item))
        item.refresh_from_db()
        self.assertEqual((item.name, item.unit, item.reorder_level), ("Match bibs", "sets", 5))
        self.assertEqual((item.facility, item.quantity, item.is_active), (self.facility, 0, True))
        self.assertIsNone(item.cost_per_unit)

    def test_owner_movements_and_history(self):
        for operation, quantity, cost in [("purchase", 4, "12.50"), ("usage", 1, ""), ("remove", 2, ""), ("add", 3, "")]:
            response = self.client.post(self.url("_stock", self.item), {
                "operation": operation, "quantity": quantity, "unit_cost": cost, "notes": f"{operation} recorded",
            })
            self.assertRedirects(response, self.url("_detail", self.item))
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 9)
        history = self.client.get(self.url("_history"), {"facility": self.facility.pk})
        movements = list(history.context["page"])
        self.assertEqual([row.quantity_change for row in movements], [3, -2, -1, 4])
        self.assertTrue(all(row.created_by_id == self.owner.pk for row in movements))
        self.assertEqual(movements[-1].unit_cost, Decimal("12.50"))
        self.assertContains(history, "purchase recorded")
        self.assertContains(history, self.owner.name)
        self.assertEqual(self.item.cost_per_unit, Decimal("56.75"))

    def test_reject_invalid_stock_and_insufficient_stock(self):
        for operation, quantity, cost in [
            ("usage", 6, ""), ("usage", 0, ""), ("usage", -1, ""), ("add", "1.5", ""),
            ("add", 100_000_001, ""), ("unknown", 1, ""), ("purchase", 1, ""), ("purchase", 1, "-2"),
        ]:
            with self.subTest(operation=operation, quantity=quantity, cost=cost):
                response = self.client.post(self.url("_stock", self.item), {
                    "operation": operation, "quantity": quantity, "unit_cost": cost,
                })
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 5)
        self.assertFalse(InventoryTransaction.objects.exists())

    def test_movement_insert_failure_rolls_balance_back(self):
        with patch.object(InventoryTransaction, "save", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            inventory.record_movement(actor=self.owner, item_id=self.item.pk, kind="usage", quantity_change=-1)
        self.item.refresh_from_db()
        self.assertEqual(self.item.quantity, 5)
        self.assertFalse(InventoryTransaction.objects.exists())

    def test_stats_and_filters_use_scoped_data(self):
        InventoryItem.objects.create(facility=self.facility, name="Spare net", unit="pieces", is_active=False)
        InventoryItem.objects.create(facility=self.facility, name="Missing net", unit="pieces")
        response = self.client.get(self.url())
        self.assertEqual(response.context["stats"], {"total": 4, "active": 3, "low": 2, "out": 1})
        self.assertContains(response, "All Facilities")
        self.assertContains(response, 'data-stock="low"')
        self.assertContains(response, 'data-stock="out"')
        self.assertContains(response, 'data-stock="in"')
        self.assertNotContains(response, self.secret.name)
        filtered = self.client.get(self.url(), {"facility": self.second.pk, "category": "Training", "q": "cones", "stock": "low"})
        self.assertEqual([item.pk for item in filtered.context["page"]], [self.unassigned.pk])
        self.assertEqual(filtered.context["stats"], {"total": 1, "active": 1, "low": 1, "out": 0})
        low = self.client.get(self.url(), {"stock": "low"})
        self.assertEqual({item.name for item in low.context["page"]}, {"Training cones", "Missing net"})

    def test_item_and_history_pagination(self):
        InventoryItem.objects.bulk_create([
            InventoryItem(facility=self.facility, name=f"Net {index}", unit="pieces") for index in range(21)
        ])
        InventoryTransaction.objects.bulk_create([
            InventoryTransaction(item=self.item, created_by=self.owner, kind="adjustment", quantity_change=1)
            for _ in range(26)
        ])
        response = self.client.get(self.url(), {"facility": self.facility.pk, "page": 2})
        self.assertEqual(len(response.context["page"]), 2)
        self.assertContains(response, f"?facility={self.facility.pk}&amp;page=1")
        response = self.client.get(self.url("_detail", self.item), {"page": 2})
        self.assertEqual(len(response.context["page"]), 1)

    def test_active_stock_totals_filters_and_owner_only_cost(self):
        inactive = InventoryItem.objects.create(
            facility=self.facility, name="Archived stock", unit="pieces", quantity=50,
            cost_per_unit=Decimal("100.00"), is_active=False,
        )
        response = self.client.get(self.url())
        self.assertEqual(response.context["totals"], {"units": 7, "stock_value": Decimal("283.75")})
        self.assertContains(response, "Estimated stock value")
        self.assertContains(response, "Unit Cost")
        self.assertEqual(response.context["page"][0], self.unassigned)
        active = self.client.get(self.url(), {"activity": "active"})
        self.assertEqual({item.pk for item in active.context["page"]}, {self.item.pk, self.unassigned.pk})
        disabled = self.client.get(self.url(), {"activity": "inactive"})
        self.assertEqual(list(disabled.context["page"]), [inactive])
        self.client.force_login(self.staff)
        staff = self.client.get(self.url(role="staff"))
        self.assertEqual(staff.context["totals"], {"units": 5})
        self.assertNotContains(staff, "Estimated stock value")
        self.assertNotContains(staff, "Unit Cost")
        self.assertNotContains(staff, "56.75")

    def test_owner_section_tabs_and_staff_navigation(self):
        names = ("operations_overview", "expenses", "inventory", "inventory_history", "maintenance")
        overview = self.client.get(reverse("owner:operations_overview"))
        links = [reverse(f"owner:{name}") for name in names]
        tabs = overview.content.decode().split('<nav class="inventory-tabs"', 1)[1].split("</nav>", 1)[0]
        self.assertEqual([tabs.index(f'href="{link}"') for link in links],
                         sorted(tabs.index(f'href="{link}"') for link in links))
        self.assertContains(overview, "Expenses &amp; Inventory")
        self.assertEqual(overview.context["totals"]["stock_value"], Decimal("283.75"))
        self.assertContains(self.client.get(links[1]), "Expenses are coming in M09")
        self.assertContains(self.client.get(links[3]), 'aria-current="page">Stock Transactions')
        self.client.force_login(self.staff)
        staff = self.client.get(self.url(role="staff"))
        self.assertNotContains(staff, ">Expenses</a>")
        self.assertNotContains(staff, ">Overview</a>")
        self.assertContains(staff, reverse("staff:maintenance"))
        self.assertEqual(self.client.get(links[0]).status_code, 403)
        self.assertEqual(self.client.get(links[1]).status_code, 403)

    def test_foreign_owner_and_archived_facility_isolation(self):
        for endpoint in ("_detail", "_edit", "_stock", "_deactivate"):
            self.assertEqual(self.client.get(self.url(endpoint, self.secret)).status_code, 404)
        self.assertEqual(self.client.post(self.url("_deactivate", self.secret)).status_code, 404)
        response = self.client.post(self.url("_create"), {
            "facility": self.foreign.pk, "name": "Forged facility", "unit": "pieces", "reorder_level": 1,
        })
        self.assertIn("facility", response.context["form"].errors)
        self.facility.deleted_at = timezone.now()
        self.facility.save(update_fields=["deleted_at"])
        self.assertEqual(self.client.get(self.url("_detail", self.item)).status_code, 404)

    def test_activation_is_confirmed_and_preserves_history(self):
        inventory.record_movement(actor=self.owner, item_id=self.item.pk, kind="usage", quantity_change=-1)
        path = self.url("_deactivate", self.item)
        self.assertContains(self.client.get(path), "Confirm deactivation")
        self.item.refresh_from_db()
        self.assertTrue(self.item.is_active)
        self.assertEqual(Client(enforce_csrf_checks=True).post(path).status_code, 403)
        self.assertRedirects(self.client.post(path), self.url("_detail", self.item))
        self.assertEqual(self.client.post(self.url("_stock", self.item), {"operation": "add", "quantity": 1}).status_code, 404)
        self.assertContains(self.client.get(self.url("_detail", self.item)), "Usage")
        self.assertRedirects(self.client.post(self.url("_activate", self.item)), self.url("_detail", self.item))
        self.item.refresh_from_db()
        self.assertTrue(self.item.is_active)
        self.assertEqual(self.item.quantity, 4)

    def test_staff_assigned_workflow_and_cost_restrictions(self):
        inventory.record_movement(actor=self.owner, item_id=self.item.pk, kind="purchase",
                                  quantity_change=1, unit_cost=Decimal("71.23"))
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url()).status_code, 403)
        for target in (self.unassigned, self.secret):
            for endpoint in ("_detail", "_edit", "_stock"):
                self.assertEqual(self.client.get(self.url(endpoint, target, "staff")).status_code, 404)
        response = self.client.post(self.url("_stock", self.unassigned, "staff"), {"operation": "usage", "quantity": 1})
        self.assertEqual(response.status_code, 404)
        response = self.client.get(self.url("_detail", self.item, "staff"))
        self.assertNotContains(response, "56.75")
        self.assertNotContains(response, "71.23")
        self.assertNotContains(response, "Deactivate")
        response = self.client.post(self.url("_create", role="staff"), {
            "facility": self.second.pk, "name": "Field markers", "unit": "pieces", "reorder_level": 2,
        })
        self.assertIn("facility", response.context["form"].errors)
        response = self.client.post(self.url("_create", role="staff"), {
            "facility": self.facility.pk, "name": "Field markers", "unit": "pieces", "reorder_level": 2,
            "cost_per_unit": "125.00",
        })
        created = InventoryItem.objects.get(name="Field markers")
        self.assertRedirects(response, self.url("_detail", created, "staff"))
        self.assertIsNone(created.cost_per_unit)
        response = self.client.post(self.url("_edit", self.item, "staff"), {
            "name": "Match balls", "unit": "pieces", "reorder_level": 2, "cost_per_unit": "0.01",
            "is_active": False, "facility": self.second.pk,
        })
        self.assertRedirects(response, self.url("_detail", self.item, "staff"))
        path = self.url("_stock", self.item, "staff")
        self.assertNotContains(self.client.get(path), "Purchase unit cost")
        self.assertRedirects(self.client.post(path, {"operation": "add", "quantity": 2, "unit_cost": "10.50"}),
                             self.url("_detail", self.item, "staff"))
        denied = self.client.post(path, {"operation": "purchase", "quantity": 2, "unit_cost": "10"})
        self.assertIn("operation", denied.context["form"].errors)
        self.assertEqual(self.client.post(self.url("_deactivate", self.item)).status_code, 403)
        self.item.refresh_from_db()
        self.assertEqual((self.item.name, self.item.facility, self.item.cost_per_unit, self.item.is_active),
                         ("Match balls", self.facility, Decimal("56.75"), True))
        move = InventoryTransaction.objects.get(created_by=self.staff)
        self.assertEqual((move.kind, move.quantity_change, move.unit_cost), ("adjustment", 2, None))

    def test_inactive_staff_and_grants_cannot_write(self):
        self.client.force_login(self.staff)
        path = self.url("_stock", self.item, "staff")
        self.assignment.is_active = False
        self.assignment.save(update_fields=["is_active"])
        self.assertEqual(self.client.post(path, {"operation": "usage", "quantity": 1}).status_code, 404)
        self.assertContains(self.client.get(self.url(role="staff")), "no active facility assignments")
        with self.assertRaises(PermissionDenied):
            inventory.record_movement(actor=self.staff, item_id=self.item.pk, kind="usage", quantity_change=-1)
        self.assignment.is_active = True
        self.assignment.save(update_fields=["is_active"])
        User.objects.filter(pk=self.staff.pk).update(is_active=False)
        self.assertEqual(self.client.post(path, {"operation": "usage", "quantity": 1}).status_code, 302)
        with self.assertRaises(PermissionDenied):
            inventory.record_movement(actor=self.staff, item_id=self.item.pk, kind="usage", quantity_change=-1)
        self.assertFalse(InventoryTransaction.objects.exists())


class ConcurrentInventoryTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_competing_deductions_cannot_overdraw(self):
        owner = make_user("Race Owner", User.Role.OWNER)
        facility = make_facility(owner, "Race Arena")
        item = InventoryItem.objects.create(facility=facility, name="Balls", quantity=5, unit="pieces")
        barrier = Barrier(2, timeout=10)

        def deduct(_):
            close_old_connections()
            try:
                actor = User.objects.get(pk=owner.pk)
                barrier.wait()
                inventory.record_movement(actor=actor, item_id=item.pk, kind="usage", quantity_change=-4)
            except ValidationError as error:
                return error.messages[0]
            finally:
                connections.close_all()
            return "Recorded"

        with ThreadPoolExecutor(max_workers=2) as workers:
            outcomes = list(workers.map(deduct, range(2)))
        self.assertCountEqual(outcomes, ["Recorded", "Insufficient stock. Available: 1 pieces."])
        item.refresh_from_db()
        self.assertEqual(item.quantity, 1)
        self.assertEqual(InventoryTransaction.objects.get(item=item).quantity_change, -4)
