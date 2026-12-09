import os
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from core.models import (
    Booking, Expense, Facility, InventoryItem, InventoryTransaction, MaintenanceRecord,
    Payment, PricingRule, StaffAssignment, Turf,
)
from core.services.pricing import replace_schedule


class Command(BaseCommand):
    help = "Create the local TurfMate demo dataset. Existing records keep their values."

    @transaction.atomic
    def handle(self, *args, **options):
        users = {}
        for role in User.Role:
            email = f"{role.value}@demo.example"
            user, created = User.objects.get_or_create(
                email=email, defaults={"role": role, "name": f"Demo {role.label}"},
            )
            if created:
                user.set_password(os.getenv("DEMO_PASSWORD") or None)
                user.save(update_fields=["password"])
            users[role] = user

        owner = User.objects.select_for_update().get(pk=users[User.Role.OWNER].pk)
        customer = users[User.Role.CUSTOMER]
        staff = users[User.Role.STAFF]
        # Fixed local times keep the same overnight booking on every run.
        start = timezone.make_aware(datetime(2026, 12, 12, 23))
        end = start + timedelta(hours=2)
        facility, _ = Facility.objects.get_or_create(
            owner=owner, name="TurfMate Demo Arena",
            defaults={"address": "Demo Sports Road", "city": "Lahore",
                      "approval_status": "approved", "reviewer": users[User.Role.SUPER_ADMIN],
                      "reviewed_at": start - timedelta(days=5)},
        )
        turf, turf_created = Turf.objects.get_or_create(
            facility=facility, name="Cricket One",
            defaults={"sport": "cricket", "hourly_price": Decimal("2000.00")},
        )
        Turf.objects.get_or_create(facility=facility, name="Football One",
                                   defaults={"sport": "football", "hourly_price": Decimal("2500.00")})
        StaffAssignment.objects.get_or_create(facility=facility, staff=staff, defaults={"assigned_by": owner})
        if turf_created:
            replace_schedule(turf, [PricingRule(
                name="Saturday night", weekday=5, start_time=time(22), end_time=time(2),
                hourly_price=Decimal("2400.00"),
            )])
        booking, _ = Booking.objects.get_or_create(
            turf=turf, start_at=start, customer=customer,
            defaults={"end_at": end, "customer_name": customer.name, "customer_phone": "00000000000",
                      "total_amount": Decimal("4800.00"), "created_by": customer,
                      "status": "confirmed", "source": "online"},
        )
        Payment.objects.get_or_create(
            booking=booking, notes="Demo advance",
            defaults={"amount": Decimal("1000.00"), "method": "cash", "paid_at": start,
                      "recorded_by": owner},
        )
        item, _ = InventoryItem.objects.get_or_create(
            facility=facility, name="Practice balls",
            defaults={"unit": "pieces", "cost_per_unit": Decimal("150.00"), "reorder_level": 2},
        )
        movement, added = InventoryTransaction.objects.get_or_create(
            item=item, notes="Demo opening purchase",
            defaults={"created_by": owner, "kind": "purchase", "quantity_change": 10,
                      "unit_cost": Decimal("150.00")},
        )
        if added:
            item.quantity += movement.quantity_change
            item.save(update_fields=["quantity", "updated_at"])
        MaintenanceRecord.objects.get_or_create(
            turf=turf, start_at=end + timedelta(days=1),
            defaults={"created_by": staff, "description": "Pitch inspection",
                      "end_at": end + timedelta(days=1, hours=1)},
        )
        Expense.objects.get_or_create(
            facility=facility, description="Demo cleaning", expense_date=start.date(),
            defaults={"created_by": owner, "category": "Cleaning", "amount": Decimal("600.00")},
        )
        self.stdout.write(self.style.SUCCESS("Demo data ready."))
