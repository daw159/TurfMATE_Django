import csv
import re
from datetime import datetime, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from core.models import Booking, Expense, Facility, InventoryItem, InventoryTransaction, MaintenanceRecord, Payment, StaffAssignment, Turf
from core.services.pricing import LOCAL_ZONE


PKT = datetime(2026, 1, 5, tzinfo=LOCAL_ZONE)
DAY = {"start": "2026-01-05", "end": "2026-01-05"}


class ReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role in User.Role.values:
            setattr(cls, role, User.objects.create_user(email=f"{role}@example.test", name=role, role=role))
        cls.other = User.objects.create_user(email="other@example.test", name="Other", role=User.Role.OWNER)
        cls.facility = cls.make_facility(cls.owner, "Main")
        cls.second = cls.make_facility(cls.owner, "Second")
        cls.foreign = cls.make_facility(cls.other, "Foreign")
        cls.archived = cls.make_facility(cls.owner, "Archived")
        Facility.objects.filter(pk=cls.archived.pk).update(deleted_at=PKT)
        cls.turf = cls.make_turf(cls.facility)
        cls.sibling = cls.make_turf(cls.facility, "Second Turf")
        cls.remote = cls.make_turf(cls.second)
        cls.foreign_turf = cls.make_turf(cls.foreign)
        cls.archived_turf = cls.make_turf(cls.archived)
        cls.completed = cls.make_booking(cls.turf, PKT + timedelta(hours=23), "100.23", customer=cls.customer)
        cls.confirmed = cls.make_booking(cls.sibling, PKT, "60.00", Booking.Status.CONFIRMED)
        cls.make_booking(cls.turf, PKT + timedelta(hours=5), "200", Booking.Status.PENDING)
        cls.closed = cls.make_booking(cls.turf, PKT + timedelta(hours=6), "300", Booking.Status.CANCELLED)
        cls.make_booking(cls.turf, PKT - timedelta(seconds=1), "400")
        cls.make_booking(cls.turf, PKT + timedelta(days=1), "500")
        cls.make_booking(cls.remote, PKT, "600")
        cls.make_booking(cls.foreign_turf, PKT, "700")
        cls.make_booking(cls.archived_turf, PKT, "800")
        for booking, amount, offset, kind in (
            (cls.completed, "60.10", 0, Payment.Kind.RECEIVED),
            (cls.completed, "5.05", 1, Payment.Kind.REFUNDED),
            (cls.completed, "8.00", 24, Payment.Kind.RECEIVED),
            (cls.closed, "10.00", 0, Payment.Kind.RECEIVED),
            (cls.confirmed, "2.00", 1, Payment.Kind.RECEIVED),
            (cls.foreign_turf.booking_set.get(), "20.00", 1, Payment.Kind.RECEIVED),
        ):
            Payment.objects.create(booking=booking, amount=amount, method=Payment.Method.CASH, kind=kind,
                                   paid_at=PKT + timedelta(hours=offset), recorded_by=booking.created_by)
        for facility, amount in ((cls.facility, "20.15"), (cls.second, "10"), (cls.foreign, "55")):
            Expense.objects.create(facility=facility, created_by=facility.owner, category="Maintenance",
                                   description='=Untrusted, "memo"', expense_date=PKT.date(), amount=amount)
        cls.item = InventoryItem.objects.create(facility=cls.facility, name="Balls", category="Equipment",
                                               quantity=2, reorder_level=3, unit="each", cost_per_unit="14.11")
        movement = InventoryTransaction.objects.create(item=cls.item, created_by=cls.owner,
                                                       kind=InventoryTransaction.Kind.USAGE, quantity_change=-3)
        InventoryTransaction.objects.filter(pk=movement.pk).update(created_at=PKT)
        MaintenanceRecord.objects.create(turf=cls.turf, created_by=cls.owner, description="Resurface",
                                         start_at=PKT, cost="77.10")
        StaffAssignment.objects.create(facility=cls.facility, staff=cls.staff, assigned_by=cls.owner)

    @classmethod
    def make_facility(cls, owner, name):
        return Facility.objects.create(owner=owner, name=name, address="Lahore",
                                       approval_status=Facility.ApprovalStatus.APPROVED)

    @staticmethod
    def make_turf(facility, name="Turf"):
        return Turf.objects.create(facility=facility, name=name, sport=Turf.Sport.CRICKET, hourly_price=100)

    @staticmethod
    def make_booking(turf, start, amount, status=Booking.Status.COMPLETED, customer=None):
        return Booking.objects.create(turf=turf, start_at=start, end_at=start + timedelta(hours=2),
                                      status=status, total_amount=amount, source=Booking.Source.PHONE,
                                      customer_name="Guest", created_by=turf.facility.owner, customer=customer)

    def report(self, section, **filters):
        return self.client.get(reverse("owner:report_section", args=[section]), {**DAY, **filters})

    @staticmethod
    def read_csv(response):
        return list(csv.reader(b"".join(response.streaming_content).decode("utf-8").splitlines()))

    def test_booking_report_uses_local_start_counts_once_and_validates_filters(self):
        self.client.force_login(self.owner)
        response = self.report("bookings", facility=self.facility.pk)
        self.assertContains(response, "Booking trend")
        self.assertEqual(dict(response.context["stats"]), {
            "Reservations": 4, "Confirmed and completed": 2, "Booked hours": Decimal(4),
            "Cancelled or rejected (%)": Decimal(25),
        })
        self.assertEqual(dict(response.context["money"])["Booking value"], Decimal("160.23"))
        charts = response.context["charts"]
        self.assertEqual(response.context["trend_chart"][4][0][3][0][2:], (4, "05 Jan"))
        self.assertEqual(charts[0][1][1][1][0][:2], ("Monday", 4))
        self.assertEqual(self.report("bookings", status="pending").context["page"].paginator.count, 1)
        self.assertEqual(self.report("bookings", turf=self.turf.pk).context["page"].paginator.count, 3)
        self.assertEqual(self.report("bookings").context["page"].paginator.count, 5)
        self.assertEqual(self.report("bookings", turf=self.remote.pk, facility=self.facility.pk).status_code, 400)

    def test_finance_uses_distinct_date_bases_and_facility_cost(self):
        self.client.force_login(self.owner)
        response = self.report("financial", turf=self.turf.pk)
        self.assertContains(response, "Expenses cover all of Main")
        self.assertEqual(dict(response.context["money"]), {
            "Booking revenue": Decimal("100.23"), "Gross receipts": Decimal("70.10"), "Refunds": Decimal("5.05"),
            "Net payments collected": Decimal("65.05"), "Outstanding balance": Decimal("37.18"),
            "Recorded facility expenses": Decimal("20.15"), "Cash surplus / deficit": Decimal("44.90"),
        })
        self.assertEqual(response.context["main_table"][2][0][-2:], ("63.05", "37.18"))
        amounts = [series[3][0][2] for series in response.context["trend_chart"][4]]
        self.assertEqual(amounts, [Decimal("100.23"), Decimal("65.05"), Decimal("20.15")])
        self.assertContains(self.report("overview", facility=self.facility.pk), "Recent expenses")

    def test_inventory_snapshot_and_dated_activity(self):
        self.client.force_login(self.owner)
        response = self.report("inventory", facility=self.facility.pk)
        self.assertContains(response, "Low-stock watchlist")
        self.assertEqual(dict(response.context["money"]), {
            "Estimated stock value": Decimal("28.22"), "Recorded maintenance cost": Decimal("77.10"),
        })
        self.assertEqual(dict(response.context["stats"])["Stock movements"], 1)
        self.assertEqual(dict(response.context["stats"])["Units removed"], 3)
        self.assertEqual(self.report("inventory", start="2026-01-06", end="2026-01-06").context["main_table"][2], [])

    def test_owner_and_platform_routes_enforce_roles_and_data_scope(self):
        owner_url = reverse("owner:reports")
        admin_url = reverse("super_admin:reports")
        download = reverse("owner:reports_download")
        self.assertEqual(self.client.get(owner_url).status_code, 302)
        for user in (self.staff, self.customer, self.super_admin):
            self.client.force_login(user)
            self.assertEqual(self.client.get(owner_url).status_code, 403)
            self.assertEqual(self.client.get(download).status_code, 403)
        self.client.force_login(self.staff)
        self.assertNotContains(self.client.get(reverse("staff:dashboard")), owner_url)
        self.assertEqual(self.client.get(admin_url).status_code, 403)
        self.client.force_login(self.customer)
        summary = self.client.get(reverse("customer:bookings")).context["booking_counts"]
        self.assertEqual(sum(count for _, count in summary), 1)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(admin_url).status_code, 403)
        for facility in (self.foreign, self.archived):
            self.assertEqual(self.report("bookings", facility=facility.pk).status_code, 400)
            self.assertEqual(self.client.get(download, {"facility": facility.pk}).status_code, 400)
        self.assertEqual(self.report("financial", turf=self.foreign_turf.pk).status_code, 400)

    def test_platform_groups_creation_dates_and_excludes_archived_facilities(self):
        Booking.objects.filter(pk__in=[self.completed.pk, self.confirmed.pk]).update(created_at=PKT)
        Booking.objects.filter(pk=self.completed.pk).update(start_at=PKT - timedelta(days=2))
        Facility.objects.filter(pk__in=[self.facility.pk, self.archived.pk]).update(created_at=PKT)
        User.objects.filter(pk__in=[self.customer.pk, self.owner.pk]).update(date_joined=PKT)
        self.client.force_login(self.super_admin)
        response = self.client.get(reverse("super_admin:reports"), DAY)
        self.assertContains(response, "Daily activity")
        self.assertEqual(response.context["completed"], Decimal("100.23"))
        self.assertEqual(dict(response.context["stats"]), {
            "Bookings created": 2, "New customers": 1, "New owners": 1, "New facilities": 1,
        })
        self.assertEqual(response.context["charts"][0][1][0][:2], ("05 Jan", 2))
        self.assertContains(self.client.get(reverse("super_admin:dashboard")), "Platform reports")

    def test_empty_invalid_and_unsafe_filters(self):
        self.client.force_login(self.owner)
        self.assertContains(self.report("bookings", start="2030-01-01", end="2030-01-01"), "No records match")
        for filters in ({"start": "not-a-date"}, {"end": "2026-01-04"}, {"facility": "invalid"},
                        {"start": "2010-01-01"}, {"end": "9999-12-31"}, {"status": "bogus"}):
            with self.subTest(filters=filters):
                self.assertEqual(self.report("bookings", **filters).status_code, 400)
        self.assertEqual(self.report("export", type="unknown").status_code, 400)
        self.assertEqual(self.client.get(reverse("owner:reports_download"), {"type": "unknown"}).status_code, 400)
        self.assertEqual(self.client.post(reverse("owner:reports")).status_code, 405)

    def test_exports_match_preview_and_cover_all_pages(self):
        self.client.force_login(self.owner)
        for kind in ("bookings", "payments", "expenses", "inventory", "stock", "maintenance"):
            with self.subTest(kind=kind):
                preview = self.report("export", type=kind, facility=self.facility.pk)
                self.assertContains(preview, "Download CSV")
                response = self.client.get(preview.context["download_url"])
                self.assertEqual(response.status_code, 200)
                self.assertIn(f"turfmate-{kind}.csv", response["Content-Disposition"])
                header, *rows = self.read_csv(response)
                _, columns, data = preview.context["main_table"]
                self.assertEqual(header, list(columns))
                if kind == "expenses":
                    self.assertEqual(rows[0][-2:], ["'=Untrusted, \"memo\"", "20.15"])
                    rows[0][-2] = rows[0][-2][1:]
                self.assertEqual(rows, [[str(cell) for cell in row] for row in data])
        for _ in range(25):
            self.make_booking(self.turf, PKT, "1.25")
        preview = self.report("export", type="bookings", facility=self.facility.pk, page=2)
        self.assertEqual(len(preview.context["main_table"][2]), 4)
        self.assertEqual(len(self.read_csv(self.client.get(preview.context["download_url"]))), 30)

    def test_financial_statement_preview_and_csv_share_summary_and_detail(self):
        self.client.force_login(self.owner)
        preview = self.report("export", type="financial", facility=self.facility.pk)
        self.assertContains(preview, "Download PDF")
        self.assertContains(preview, "Booking balances")
        summary = preview.context["tables"][0]
        totals = {label: value for label, value, _ in summary[2]}
        self.assertEqual(totals, {
            "Confirmed and completed booking value": "160.23",
            "Actual payments received (gross)": "72.10",
            "Refunds paid": "5.05",
            "Net collections": "67.05",
            "Current outstanding balance": "95.18",
            "Recorded facility expenses": "20.15",
            "Net cash after recorded expenses": "46.90",
            "Collection rate": "",
        })
        bookings = {row[0]: row for row in preview.context["main_table"][2]}
        self.assertEqual(bookings[self.completed.pk][-5:], ("100.23", "68.10", "5.05", "63.05", "37.18"))
        self.assertEqual(bookings[self.closed.pk][-1], "")
        exported = self.read_csv(self.client.get(preview.context["download_url"]))
        self.assertEqual(exported[:9], [list(summary[1]), *map(list, summary[2])])
        for detail in ("bookings", "payments", "expenses"):
            with self.subTest(detail=detail):
                response = self.report("export", type="financial", facility=self.facility.pk, detail=detail)
                title, columns, rows = response.context["main_table"]
                offset = exported.index([title]) + 1
                self.assertEqual(exported[offset], list(columns))
                data = [list(map(str, row)) for row in rows]
                if detail == "expenses":
                    data[0][-2] = "'" + data[0][-2]
                self.assertEqual(exported[offset + 1:offset + 1 + len(data)], data)

    def test_every_export_produces_a_pdf_for_the_validated_preview(self):
        self.client.force_login(self.owner)
        for kind in ("financial", "bookings", "payments", "expenses", "inventory", "stock", "maintenance"):
            with self.subTest(kind=kind):
                preview = self.report("export", type=kind, facility=self.facility.pk)
                self.assertContains(preview, "Download PDF")
                response = self.client.get(preview.context["pdf_url"])
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Content-Type"], "application/pdf")
                self.assertIn(f"turfmate-{kind}.pdf", response["Content-Disposition"])
                self.assertIn("no-store", response["Cache-Control"])
                body = b"".join(response.streaming_content)
                self.assertTrue(body.startswith(b"%PDF-"))
                self.assertIn(b"/Author (TurfMate)", body)
                self.assertTrue(body.rstrip().endswith(b"%%EOF"))

    def test_pdf_spans_pages_and_honors_permissions_and_invalid_filters(self):
        pdf_url = reverse("owner:reports_pdf")
        self.assertEqual(self.client.get(pdf_url).status_code, 302)
        for user in (self.staff, self.customer, self.super_admin):
            self.client.force_login(user)
            self.assertEqual(self.client.get(pdf_url).status_code, 403)
        self.client.force_login(self.owner)
        for filters in ({"facility": self.foreign.pk}, {"facility": self.archived.pk}, {"type": "unknown"},
                        {"start": "bad"}):
            self.assertEqual(self.client.get(pdf_url, {**DAY, **filters}).status_code, 400)
        for _ in range(48):
            self.make_booking(self.turf, PKT, "1.25")
        response = self.client.get(pdf_url, {**DAY, "type": "bookings", "facility": self.facility.pk})
        pdf = b"".join(response.streaming_content)
        self.assertGreater(len(re.findall(rb"/Type\s*/Page\b", pdf)), 1)
        empty = self.client.get(pdf_url, {"type": "bookings", "start": "2030-01-01", "end": "2030-01-01"})
        self.assertEqual(empty.status_code, 200)
