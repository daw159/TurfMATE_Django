from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from decimal import Decimal
from threading import Barrier

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connections
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core.models import Booking, MaintenanceRecord, StaffAssignment, Turf
from core.services import maintenance
from core.test_booking import book_customer, make_booking_turf
from core.test_inventory import make_facility, make_user


def upcoming_overnight():
    return datetime.combine(timezone.localdate() + timedelta(days=2), time(23), timezone.get_current_timezone())


class MaintenanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.turf = make_booking_turf("owner@maintenance.example")
        cls.owner = cls.turf.facility.owner
        cls.other_turf = make_booking_turf("outside@maintenance.example")
        cls.staff = make_user("Maintenance staff", User.Role.STAFF)
        cls.customer = make_user("Maintenance customer", User.Role.CUSTOMER)
        cls.assignment = StaffAssignment.objects.create(
            facility=cls.turf.facility, staff=cls.staff, assigned_by=cls.owner,
        )
        cls.second = make_facility(cls.owner, "South Sports Park")
        cls.second_turf = Turf.objects.create(
            facility=cls.second, name="Practice pitch", sport=cls.turf.sport, hourly_price=1000,
        )
        cls.start = upcoming_overnight()
        cls.end = cls.start + timedelta(hours=2)

    def setUp(self):
        self.client.force_login(self.owner)

    def url(self, suffix="", *args, role="owner"):
        return reverse(f"{role}:maintenance{suffix}", args=args)

    def payload(self, **fields):
        return {
            "facility": self.turf.facility_id, "turf": self.turf.pk, "description": "Resurface the pitch",
            "start_at": self.start.isoformat(), "end_at": self.end.isoformat(), "cost": "127.50",
        } | fields

    def schedule(self, **fields):
        return maintenance.save_maintenance(**({
            "actor": self.owner, "turf_id": self.turf.pk, "description": "Resurface the pitch",
            "start_at": self.start, "end_at": self.end, "cost": Decimal("127.50"),
        } | fields))

    def test_owner_creates_edits_and_moves_record_to_an_owned_turf(self):
        response = self.client.post(self.url("_create"), self.payload())
        record = MaintenanceRecord.objects.get()
        self.assertRedirects(response, self.url("_detail", record.pk))
        self.assertEqual(record.cost, Decimal("127.50"))
        self.assertEqual(record.created_by, self.owner)
        self.assertEqual(record.status, MaintenanceRecord.Status.PLANNED)
        self.assertContains(self.client.get(self.url("_detail", record.pk)), "Resurface the pitch")
        response = self.client.post(self.url("_edit", record.pk), self.payload(
            facility=self.second.pk, turf=self.second_turf.pk, description="Replace netting", status="completed",
        ))
        self.assertRedirects(response, self.url("_detail", record.pk))
        record.refresh_from_db()
        self.assertEqual(record.turf, self.second_turf)
        self.assertEqual(record.description, "Replace netting")
        self.assertEqual(record.status, MaintenanceRecord.Status.PLANNED)

    def test_validates_turf_membership_interval_and_foreign_scope(self):
        url = self.url("_create")
        for data, error in [
            (self.payload(turf=self.second_turf.pk), "Choose a turf in the selected facility"),
            (self.payload(turf=self.other_turf.pk), "Select a valid choice"),
            (self.payload(end_at=self.start.isoformat()), "End must be after start"),
            (self.payload(cost="-1"), "greater than or equal to 0"),
        ]:
            with self.subTest(data=data):
                self.assertContains(self.client.post(url, data), error)
        self.assertFalse(MaintenanceRecord.objects.exists())

    def test_edit_form_preserves_seconds_of_existing_maintenance_window(self):
        start = self.start.replace(second=17)
        end = self.end.replace(second=34)
        record = self.schedule(start_at=start, end_at=end)
        edit = self.url("_edit", record.pk)
        response = self.client.get(edit)
        self.assertContains(response, f'value="{start:%Y-%m-%dT%H:%M:%S}"')
        self.assertContains(response, f'value="{end:%Y-%m-%dT%H:%M:%S}"')

    def test_staff_can_operate_at_assigned_facility_and_cannot_read_or_change_cost(self):
        record = self.schedule()
        hidden_record = self.schedule(turf_id=self.second_turf.pk, description="Unassigned maintenance")
        self.client.force_login(self.staff)
        dashboard = self.client.get(self.url(role="staff"))
        self.assertNotContains(dashboard, "Unassigned maintenance")
        self.assertNotContains(dashboard, "127.50")
        self.assertNotContains(self.client.get(self.url("_detail", record.pk, role="staff")), "127.50")
        self.assertNotContains(self.client.get(self.url("_edit", record.pk, role="staff")), 'name="cost"')
        self.assertEqual(self.client.get(self.url("_detail", hidden_record.pk, role="staff")).status_code, 404)
        self.assertEqual(self.client.post(self.url("_status", hidden_record.pk, "completed", role="staff")).status_code, 404)
        self.assertContains(self.client.post(self.url("_create", role="staff"), self.payload(
            facility=self.second.pk, turf=self.second_turf.pk,
        )), "Select a valid choice")
        self.client.post(self.url("_edit", record.pk, role="staff"), self.payload(cost="999.99", description="Net repair"))
        record.refresh_from_db()
        self.assertEqual(record.description, "Net repair")
        self.assertEqual(record.cost, Decimal("127.50"))
        response = self.client.post(self.url("_create", role="staff"), self.payload(cost="999.99"))
        created = MaintenanceRecord.objects.get(created_by=self.staff)
        self.assertRedirects(response, self.url("_detail", created.pk, role="staff"))
        self.assertEqual(created.cost, Decimal("0.00"))
        StaffAssignment.objects.filter(pk=self.assignment.pk).update(is_active=False)
        self.assertEqual(self.client.post(self.url("_edit", record.pk, role="staff"), self.payload()).status_code, 404)
        with self.assertRaises(PermissionDenied):
            maintenance.change_maintenance_status(actor=self.staff, record=record, status="in_progress")

    def test_owner_isolation_roles_and_csrf(self):
        record = self.schedule(actor=self.other_turf.facility.owner, turf_id=self.other_turf.pk)
        self.assertEqual(self.client.get(self.url("_detail", record.pk)).status_code, 404)
        self.assertEqual(self.client.post(self.url("_edit", record.pk), self.payload()).status_code, 404)
        self.assertEqual(self.client.post(self.url("_status", record.pk, "in_progress")).status_code, 404)
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(self.url()).status_code, 403)
        self.assertEqual(self.client.get(self.url(role="staff")).status_code, 403)
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.owner)
        own_record = self.schedule()
        status = self.url("_status", own_record.pk, "in_progress")
        self.assertEqual(protected.get(status).status_code, 405)
        self.assertEqual(protected.post(status).status_code, 403)
        self.assertEqual(protected.post(self.url("_create"), self.payload()).status_code, 403)

    def test_status_actions_validate_completion_and_release_an_open_ended_block(self):
        record = self.schedule(end_at=None)
        self.assertRedirects(self.client.post(self.url("_status", record.pk, "in_progress")), self.url("_detail", record.pk))
        record.refresh_from_db()
        self.assertEqual(record.status, MaintenanceRecord.Status.IN_PROGRESS)
        with self.assertRaisesMessage(ValidationError, "Maintenance blocks"):
            book_customer(self.customer, self.turf, self.end, self.end + timedelta(hours=1))
        complete = self.url("_status", record.pk, "completed")
        self.assertContains(self.client.post(complete, {"end_at": self.start.isoformat()}), "End must be after start")
        self.assertRedirects(self.client.post(complete, {"end_at": self.end.isoformat()}), self.url("_detail", record.pk))
        record.refresh_from_db()
        self.assertEqual(record.status, MaintenanceRecord.Status.COMPLETED)
        self.assertEqual(record.end_at, self.end)
        self.assertContains(self.client.post(self.url("_status", record.pk, "in_progress"), follow=True), "action is unavailable")
        self.assertEqual(self.client.get(self.url("_edit", record.pk)).status_code, 404)
        self.assertEqual(book_customer(self.customer, self.turf, self.start, self.end).status, Booking.Status.PENDING)

    def test_filters_match_overlapping_local_dates_and_operational_scope(self):
        target = self.schedule()
        self.schedule(turf_id=self.second_turf.pk, description="Replace netting")
        self.schedule(actor=self.other_turf.facility.owner, turf_id=self.other_turf.pk, description="Other venue repair")
        response = self.client.get(self.url(), {
            "facility": self.turf.facility_id, "turf": self.turf.pk, "status": "planned",
            "date_from": self.end.date(), "date_to": self.end.date(), "q": "resurface",
        })
        self.assertEqual([record.pk for record in response.context["page"]], [target.pk])
        self.assertEqual(response.context["stats"]["planned"], 1)
        self.assertContains(response, "Clear Filters")
        self.assertContains(self.client.get(self.url()), "All Facilities")
        self.assertNotContains(self.client.get(self.url()), "Other venue repair")

    def test_pending_and_confirmed_bookings_reject_create_and_reschedule(self):
        existing = book_customer(self.customer, self.turf, self.start, self.end)
        url = self.url("_create")
        self.assertContains(self.client.post(url, self.payload(end_at="")), "overlaps a pending or confirmed booking")
        Booking.objects.filter(pk=existing.pk).update(status=Booking.Status.CONFIRMED)
        self.assertContains(self.client.post(url, self.payload()), "overlaps a pending or confirmed booking")
        record = self.schedule(start_at=self.end, end_at=self.end + timedelta(hours=1))
        self.assertContains(self.client.post(self.url("_edit", record.pk), self.payload()), "overlaps a pending or confirmed booking")
        record.refresh_from_db()
        existing.refresh_from_db()
        self.assertEqual(record.start_at, self.end)
        self.assertEqual(existing.status, Booking.Status.CONFIRMED)

    def test_booking_endpoints_block_overnight_work_and_keep_adjacent_slots_available(self):
        self.schedule()
        url = reverse("customer:turf_availability", args=[self.turf.pk])
        slots = self.client.get(url, {"date": self.end.date()}).json()["slots"]
        self.assertEqual((slots[0]["status"], slots[1]["status"]), ("maintenance", "available"))
        data = {"start_at": self.start.isoformat(), "end_at": self.end.isoformat(), "customer_phone": "03001234567"}
        self.client.force_login(self.customer)
        quote = reverse("customer:turf_quote", args=[self.turf.pk])
        book = reverse("customer:book", args=[self.turf.pk])
        self.assertIn("Maintenance blocks", self.client.get(quote, data).json()["error"])
        self.assertContains(self.client.post(book, data), "Maintenance blocks")
        manual = data | {"turf": self.turf.pk, "source": "walk_in", "customer_name": "Test Player"}
        for actor in (self.owner, self.staff):
            with self.subTest(role=actor.role):
                self.client.force_login(actor)
                self.assertIn("Maintenance blocks", self.client.get(reverse(f"{actor.role}:booking_quote"), manual).json()["error"])
                self.assertContains(self.client.post(reverse(f"{actor.role}:booking_manual"), manual), "Maintenance blocks")
        self.assertFalse(Booking.objects.exists())
        book_customer(self.customer, self.turf, self.end, self.end + timedelta(hours=1))
        book_customer(self.customer, self.turf, self.start - timedelta(hours=1), self.start)
        self.assertEqual(Booking.objects.count(), 2)


class ConcurrentMaintenanceTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_booking_and_maintenance_on_same_turf_cannot_both_commit(self):
        turf = make_booking_turf("race@maintenance.example")
        customer = make_user("Race customer", User.Role.CUSTOMER)
        start = upcoming_overnight()
        end = start + timedelta(hours=1)
        barrier = Barrier(2, timeout=10)

        def submit(kind):
            try:
                barrier.wait()
                if kind == "booking":
                    book_customer(customer, turf, start, end)
                else:
                    maintenance.save_maintenance(actor=turf.facility.owner, turf_id=turf.pk,
                                                 description="Surface work", start_at=start, end_at=end)
                return "saved"
            except ValidationError as error:
                return error.messages[0]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(submit, ("booking", "maintenance")))
        self.assertEqual(Booking.objects.count() + MaintenanceRecord.objects.count(), 1)
        self.assertEqual(outcomes.count("saved"), 1)
        self.assertTrue(any("blocks" in result or "overlaps" in result for result in outcomes))
