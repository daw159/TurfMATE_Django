from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.apps import apps
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from accounts.models import User
from core.models import Booking, Facility, InventoryItem, InventoryTransaction, MaintenanceRecord


class FoundationDatabaseTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=StringIO())

    def test_repeat_seed_preserves_data(self):
        models = [User, *apps.get_app_config("core").get_models()]
        before = {model: list(model.objects.order_by("pk").values()) for model in models}
        call_command("seed_demo", stdout=StringIO())
        for model, rows in before.items():
            self.assertEqual(list(model.objects.order_by("pk").values()), rows)
        self.assertEqual(User.objects.count(), 4)
        self.assertEqual(InventoryItem.objects.get().quantity, 10)

    def test_email_uniqueness_at_database_level(self):
        owner = User.objects.get(role="owner")
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(role="customer").update(email=owner.email.upper())
        owner.email = "  Owner@Example.TEST "
        owner.save()
        owner.refresh_from_db()
        self.assertEqual(owner.email, "owner@example.test")

    def test_booking_interval_and_price_snapshot(self):
        booking = Booking.objects.get()
        saved_total = booking.total_amount
        booking.turf.hourly_price = Decimal("9999.00")
        booking.turf.save()
        booking.refresh_from_db()
        self.assertEqual(booking.total_amount, saved_total)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Booking.objects.filter(pk=booking.pk).update(end_at=booking.start_at)
        with self.assertRaises(ProtectedError):
            Facility.objects.get().delete()

    def test_purchase_cost_and_quantity(self):
        purchases = InventoryTransaction.objects.filter(kind="purchase")
        for invalid in ({"unit_cost": None}, {"unit_cost": -1}, {"quantity_change": -1}):
            with self.subTest(invalid=invalid), self.assertRaises(IntegrityError), transaction.atomic():
                purchases.update(**invalid)

    def test_maintenance_end(self):
        record = MaintenanceRecord.objects.get()
        rows = MaintenanceRecord.objects.filter(pk=record.pk)
        rows.update(end_at=None, status="in_progress")
        with self.assertRaises(IntegrityError), transaction.atomic():
            rows.update(status="completed")
        rows.update(status="completed", end_at=record.start_at + timedelta(hours=1))
