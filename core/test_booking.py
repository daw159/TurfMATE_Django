from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from decimal import Decimal
from threading import Barrier

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from accounts.models import User
from core.models import Booking, Facility, MaintenanceRecord, PricingRule, Turf
from core.services.booking import booking_quote, change_status, create_booking, daily_slots
from core.services.pricing import LOCAL_ZONE, replace_schedule


def make_booking_turf(email):
    owner = User.objects.create_user(email, role=User.Role.OWNER, name="Venue owner")
    facility = Facility.objects.create(
        owner=owner, name="Sports Park", address="Main Road", city="Lahore", approval_status="approved",
    )
    return Turf.objects.create(facility=facility, name="Arena", sport="cricket", hourly_price=Decimal("1200.00"))


def next_saturday():
    today = timezone.localdate(timezone=LOCAL_ZONE)
    day = today + timedelta(days=(5 - today.weekday()) % 7 or 7)
    return datetime.combine(day, time(22, 30), tzinfo=LOCAL_ZONE)


def book_customer(actor, turf, start, end):
    return create_booking(actor=actor, turf=turf, start_at=start, end_at=end,
                          source=Booking.Source.ONLINE, customer_phone="0300-1234567")


class BookingEngineTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.turf = make_booking_turf("owner@booking.example")
        cls.customer = User.objects.create_user("player@booking.example", role=User.Role.CUSTOMER, name="Player")
        cls.start = next_saturday()
        cls.end = cls.start + timedelta(hours=2)

    def test_online_pricing_prorates_overnight_and_preserves_the_snapshot(self):
        replace_schedule(self.turf, [PricingRule(name="Weekend late rate", weekday=5, start_time=time(23),
                                               end_time=time(2), hourly_price=Decimal("2400.00"))])
        preview = booking_quote(self.turf, self.start, self.end)
        self.assertEqual(preview["duration_minutes"], 120)
        self.assertEqual([part["amount"] for part in preview["segments"]], [Decimal("600.00"), Decimal("3600.00")])
        booking = book_customer(self.customer, self.turf, self.start, self.end)
        self.assertEqual(booking.status, Booking.Status.PENDING)
        self.assertEqual(booking.source, Booking.Source.ONLINE)
        self.assertEqual(booking.total_amount, Decimal("4200.00"))
        self.assertEqual(booking.customer, self.customer)
        self.assertEqual(booking.created_by, self.customer)
        self.assertEqual(booking.customer_name, "Player")
        self.assertEqual(booking.customer_phone, "0300-1234567")
        replace_schedule(self.turf, [])
        Turf.objects.filter(pk=self.turf.pk).update(hourly_price=99)
        change_status(actor=self.turf.facility.owner, booking=booking, status=Booking.Status.CONFIRMED)
        booking.refresh_from_db()
        self.assertEqual(booking.total_amount, Decimal("4200.00"))
        self.assertEqual(booking.end_at.astimezone(LOCAL_ZONE).date(), self.start.date() + timedelta(days=1))

    def test_manual_booking_confirms_and_keeps_contact_snapshot(self):
        booking = create_booking(actor=self.turf.facility.owner, turf=self.turf, start_at=self.start,
                                 end_at=self.start + timedelta(minutes=30), source=Booking.Source.WALK_IN,
                                 customer_name=" Walk-in player ", customer_phone="03001234567", notes="Court 1")
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertIsNone(booking.customer_id)
        self.assertEqual(booking.created_by, self.turf.facility.owner)
        self.assertEqual((booking.customer_name, booking.notes, booking.total_amount),
                         ("Walk-in player", "Court 1", Decimal("600.00")))

    def test_pending_and_confirmed_hold_but_adjacent_intervals_are_available(self):
        first = book_customer(self.customer, self.turf, self.start, self.end)
        with self.assertRaisesMessage(ValidationError, "booked or pending"):
            book_customer(self.customer, self.turf, self.start + timedelta(minutes=30), self.end)
        self.assertEqual(daily_slots(self.turf, self.start.date())[23]["status"], "pending")
        change_status(actor=self.turf.facility.owner, booking=first, status=Booking.Status.CONFIRMED)
        self.assertEqual(daily_slots(self.turf, self.end.date())[0]["status"], "booked")
        with self.assertRaisesMessage(ValidationError, "booked or pending"):
            book_customer(self.customer, self.turf, self.start, self.end)
        adjacent = book_customer(self.customer, self.turf, self.end, self.end + timedelta(minutes=30))
        self.assertEqual(adjacent.start_at, first.end_at)

    def test_rejected_and_cancelled_bookings_release_time_and_stay_terminal(self):
        owner = self.turf.facility.owner
        first = book_customer(self.customer, self.turf, self.start, self.end)
        with self.assertRaisesMessage(ValidationError, "current booking status"):
            change_status(actor=owner, booking=first, status=Booking.Status.COMPLETED)
        change_status(actor=owner, booking=first, status=Booking.Status.REJECTED)
        self.assertEqual(daily_slots(self.turf, self.start.date())[23]["status"], "available")
        with self.assertRaises(ValidationError):
            change_status(actor=owner, booking=first, status=Booking.Status.CONFIRMED)
        second = book_customer(self.customer, self.turf, self.start, self.end)
        change_status(actor=owner, booking=second, status=Booking.Status.CONFIRMED)
        change_status(actor=owner, booking=second, status=Booking.Status.CANCELLED)
        third = book_customer(self.customer, self.turf, self.start, self.end)
        change_status(actor=owner, booking=third, status=Booking.Status.CONFIRMED)
        change_status(actor=owner, booking=third, status=Booking.Status.COMPLETED)
        with self.assertRaises(ValidationError):
            change_status(actor=owner, booking=third, status=Booking.Status.CANCELLED)
        self.assertEqual(Booking.objects.get(pk=third.pk).status, Booking.Status.COMPLETED)

    def test_invalid_intervals_and_past_times_have_no_side_effects(self):
        for start, end in (
            (self.start, self.start), (self.end, self.start), (self.start.replace(tzinfo=None), self.end),
            (self.start, self.start + timedelta(minutes=29)), (self.start, self.start + timedelta(hours=13)),
            (self.start - timedelta(days=14), self.end - timedelta(days=14)),
        ):
            with self.subTest(start=start, end=end), self.assertRaises(ValidationError):
                book_customer(self.customer, self.turf, start, end)
        self.assertFalse(Booking.objects.exists())

    def test_ineligible_turfs_and_facilities_cannot_be_booked(self):
        for model, pk, field, invalid, valid in (
            (Facility, self.turf.facility_id, "approval_status", "pending", "approved"),
            (Facility, self.turf.facility_id, "approval_status", "suspended", "approved"),
            (Facility, self.turf.facility_id, "approval_status", "rejected", "approved"),
            (Facility, self.turf.facility_id, "is_active", False, True),
            (Facility, self.turf.facility_id, "deleted_at", timezone.now(), None),
            (Turf, self.turf.pk, "status", "inactive", "active"),
            (Turf, self.turf.pk, "status", "maintenance", "active"),
            (Turf, self.turf.pk, "deleted_at", timezone.now(), None),
        ):
            with self.subTest(field=field, invalid=invalid):
                model.objects.filter(pk=pk).update(**{field: invalid})
                with self.assertRaisesMessage(ValidationError, "unavailable"):
                    book_customer(self.customer, self.turf, self.start, self.end)
                model.objects.filter(pk=pk).update(**{field: valid})

    def test_planned_and_open_maintenance_block_but_completed_does_not(self):
        maintenance = MaintenanceRecord.objects.create(
            turf=self.turf, created_by=self.turf.facility.owner, description="Service",
            start_at=self.start, end_at=self.end, status=MaintenanceRecord.Status.PLANNED,
        )
        with self.assertRaisesMessage(ValidationError, "Maintenance"):
            book_customer(self.customer, self.turf, self.start, self.end)
        self.assertEqual(daily_slots(self.turf, self.start.date())[23]["status"], "maintenance")
        maintenance.status = MaintenanceRecord.Status.IN_PROGRESS
        maintenance.end_at = None
        maintenance.save()
        with self.assertRaisesMessage(ValidationError, "Maintenance"):
            book_customer(self.customer, self.turf, self.end, self.end + timedelta(hours=1))
        maintenance.status = MaintenanceRecord.Status.COMPLETED
        maintenance.end_at = self.end
        maintenance.save()
        self.assertEqual(book_customer(self.customer, self.turf, self.start, self.end).status, Booking.Status.PENDING)

    def test_service_enforces_roles_and_facility_ownership(self):
        outsider = make_booking_turf("outside@booking.example").facility.owner
        with self.assertRaises(PermissionDenied):
            book_customer(outsider, self.turf, self.start, self.end)
        for actor in (outsider, self.customer):
            with self.assertRaises(PermissionDenied):
                create_booking(actor=actor, turf=self.turf, start_at=self.start, end_at=self.end,
                               source=Booking.Source.WALK_IN, customer_name="Player", customer_phone="03001234567")
        booking = book_customer(self.customer, self.turf, self.start, self.end)
        with self.assertRaises(PermissionDenied):
            change_status(actor=outsider, booking=booking, status=Booking.Status.CONFIRMED)


class ConcurrentBookingTests(TransactionTestCase):
    def test_only_one_concurrent_overlapping_booking_succeeds(self):
        turf = make_booking_turf("venue@race.example")
        customers = [User.objects.create_user(f"{number}@race.example", role=User.Role.CUSTOMER, name="Player")
                     for number in range(2)]
        start = next_saturday()
        barrier = Barrier(2, timeout=10)

        def submit(pk):
            close_old_connections()
            try:
                actor = User.objects.get(pk=pk)
                target = Turf.objects.get(pk=turf.pk)
                barrier.wait()
                return book_customer(actor, target, start, start + timedelta(hours=1)).pk
            except ValidationError as error:
                return error.messages[0]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(submit, [customer.pk for customer in customers]))
        self.assertEqual(Booking.objects.filter(turf=turf).count(), 1)
        self.assertIn(Booking.objects.get(turf=turf).pk, outcomes)
        self.assertIn("Part of this interval is booked or pending approval. Choose another time.", outcomes)
