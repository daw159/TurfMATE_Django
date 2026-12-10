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
from core.models import Booking, Expense, InventoryItem, Payment, StaffAssignment
from core.services import finance, inventory, maintenance
from core.test_booking import make_booking_turf, next_saturday
from core.test_inventory import make_facility, make_user
from owner.finance_submissions import submission_token


def make_booking(turf, actor, *, start=None, customer=None, status=Booking.Status.CONFIRMED, total="100.00"):
    start = start or next_saturday()
    return Booking.objects.create(
        turf=turf, start_at=start, end_at=start + timedelta(hours=1), total_amount=Decimal(total), status=status,
        created_by=actor, customer=customer, customer_name="Finance player", customer_phone="03001234567",
        source=Booking.Source.ONLINE if customer else Booking.Source.WALK_IN,
    )


class FinanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.turf = make_booking_turf("venue@finance.example")
        cls.owner = cls.turf.facility.owner
        cls.second = make_facility(cls.owner, "Second facility")
        cls.foreign = make_booking_turf("foreign@finance.example")
        cls.staff = make_user("Finance staff", User.Role.STAFF)
        cls.customer = make_user("Finance customer", User.Role.CUSTOMER)
        cls.other_customer = make_user("Foreign finance customer", User.Role.CUSTOMER)
        StaffAssignment.objects.create(facility=cls.turf.facility, staff=cls.staff, assigned_by=cls.owner)
        cls.booking = make_booking(cls.turf, cls.owner, customer=cls.customer)
        cls.other_booking = make_booking(cls.foreign, cls.foreign.facility.owner)

    def setUp(self):
        self.client.force_login(self.owner)

    def expense_data(self, *, pk=None, **fields):
        return {
            "facility": self.turf.facility_id, "category": "Utilities", "description": "Bill ref 735",
            "amount": "125.50", "expense_date": timezone.localdate(),
            "submission": submission_token(self.owner, f"expense:{pk or 'new'}"),
        } | fields

    def payment_url(self, booking=None):
        return reverse("owner:booking_payment", args=[(booking or self.booking).pk])

    def payment_token(self):
        return submission_token(self.owner, f"booking:{self.booking.pk}:payment")

    def expense(self, *, facility=None, category="Utilities", amount="25.00", when=None):
        facility = facility or self.turf.facility
        return Expense.objects.create(facility=facility, created_by=facility.owner, category=category,
                                      amount=Decimal(amount), expense_date=when or timezone.localdate())

    def payment(self, *, booking=None, amount="20.00", kind=Payment.Kind.RECEIVED, when=None):
        booking = booking or self.booking
        return Payment.objects.create(booking=booking, amount=Decimal(amount), method=Payment.Method.CASH, kind=kind,
                                      recorded_by=booking.turf.facility.owner, paid_at=when or timezone.now())

    def test_create_edit_and_validate_expenses_with_decimal_amounts(self):
        url = reverse("owner:expense_create")
        for amount in ("0", "-4.2", "100000000", "1.001", "NaN"):
            with self.subTest(amount=amount):
                self.assertEqual(self.client.post(url, self.expense_data(amount=amount)).status_code, 200)
        self.assertFalse(Expense.objects.exists())
        response = self.client.post(url, self.expense_data())
        expense = Expense.objects.get()
        detail = reverse("owner:expense_detail", args=[expense.pk])
        self.assertRedirects(response, detail)
        self.assertContains(self.client.get(detail), "Bill ref 735")
        self.assertEqual(expense.created_by, self.owner)
        self.assertEqual(expense.amount, Decimal("125.50"))
        self.assertRedirects(self.client.post(reverse("owner:expense_edit", args=[expense.pk]),
                                             self.expense_data(pk=expense.pk, amount="130.75", facility=self.second.pk)), detail)
        expense.refresh_from_db()
        self.assertEqual(expense.amount, Decimal("130.75"))
        self.assertEqual(expense.facility, self.second)
        self.assertEqual(expense.created_by, self.owner)

    def test_expense_filters_and_statistics_use_the_same_records(self):
        current = self.expense()
        current.description = "Electricity reference 998"
        current.save(update_fields=["description"])
        self.expense(category="Equipment", amount="60.00")
        self.expense(facility=self.second)
        self.expense(facility=self.foreign.facility, amount="999.00")
        url = reverse("owner:expenses")
        response = self.client.get(url, {"category": "Utilities", "q": "998", "facility": self.turf.facility_id})
        self.assertEqual(list(response.context["page"]), [current])
        self.assertEqual(response.context["stats"], {"count": 1, "total": Decimal("25.00"), "facilities": 1})
        self.assertContains(response, "All Facilities")
        self.assertNotContains(response, "999.00")
        outside = timezone.localdate() + timedelta(days=2)
        response = self.client.get(url, {"date_from": outside, "date_to": outside})
        self.assertEqual(response.context["stats"]["count"], 0)

    def test_expense_pagination_keeps_filtered_totals_and_links(self):
        day = timezone.localdate()
        Expense.objects.bulk_create([
            Expense(facility=self.turf.facility, created_by=self.owner, category="Supplies",
                    description=f"Receipt {number}", amount=Decimal("3.00"), expense_date=day)
            for number in range(26)
        ])
        self.expense(category="Utilities")
        response = self.client.get(reverse("owner:expenses"), {"category": "Supplies", "page": 2})
        self.assertEqual(len(response.context["page"]), 1)
        self.assertEqual(response.context["stats"]["total"], Decimal("78.00"))
        self.assertContains(response, "?category=Supplies&amp;page=1")

    def test_partial_full_and_invalid_payments_preserve_booking_price_and_status(self):
        url = self.payment_url()
        details = {"method": "cash", "notes": "Reference 001", "submission": self.payment_token()}
        for amount in ("0", "-0.01", "50.001", "100.01"):
            self.assertEqual(self.client.post(url, details | {"amount": amount}).status_code, 200)
        self.assertFalse(Payment.objects.exists())
        self.assertEqual(self.client.post(url, details | {"method": "unavailable", "amount": "10"}).status_code, 200)
        detail = reverse("owner:booking_detail", args=[self.booking.pk])
        self.assertRedirects(self.client.post(url, details | {"amount": "40.30"}), detail)
        self.assertContains(self.client.get(detail), "Partially paid")
        balance = finance.with_payment_balances(Booking.objects.all()).get(pk=self.booking.pk)
        self.assertEqual(balance.outstanding, Decimal("59.70"))
        self.assertContains(self.client.get(reverse("owner:bookings")), "Received")
        self.assertRedirects(self.client.post(url, details | {"amount": "59.70", "submission": self.payment_token()}), detail)
        self.assertContains(self.client.get(detail), "Paid")
        self.assertContains(self.client.post(url, details | {"amount": "0.01", "submission": self.payment_token()}),
                            "exceeds the outstanding balance")
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.total_amount, Decimal("100.00"))
        self.assertEqual(self.booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(Payment.objects.filter(recorded_by=self.owner).count(), 2)

    def test_cancelled_booking_retains_receipts_and_has_no_payable_balance(self):
        self.payment(amount="39.00")
        status = reverse("owner:booking_status", args=[self.booking.pk])
        self.client.post(status, {"status": Booking.Status.CANCELLED})
        self.assertContains(self.client.post(self.payment_url(), {
            "method": "cash", "amount": "1.00", "submission": self.payment_token(),
        }),
                            "Cannot record payments for cancelled or rejected bookings")
        row = finance.with_payment_balances(Booking.objects.all()).get(pk=self.booking.pk)
        self.assertEqual((row.net_received, row.outstanding, row.payment_status), (Decimal("39.00"), Decimal("0"), "Closed"))
        self.assertEqual(row.payment_set.count(), 1)

    def test_advance_and_booking_save_atomically_and_staff_cannot_record_advances(self):
        start = next_saturday() + timedelta(days=9)
        data = {
            "turf": self.turf.pk, "start_at": start.isoformat(), "end_at": (start + timedelta(hours=1)).isoformat(),
            "source": "walk_in", "customer_name": "Advance player", "customer_phone": "03001234567",
            "advance": "99999999.99", "payment_method": "cash", "payment_notes": "Desk advance",
            "submission": submission_token(self.owner, "booking:advance"),
        }
        url = reverse("owner:booking_manual")
        self.assertContains(self.client.post(url, data), "exceeds the outstanding balance")
        self.assertFalse(Booking.objects.filter(customer_name="Advance player").exists())
        self.assertEqual(self.client.post(url, data | {"advance": "50.00"}).status_code, 302)
        payment = Payment.objects.get()
        self.assertEqual((payment.amount, payment.notes), (Decimal("50.00"), "Desk advance"))
        self.assertEqual(payment.booking.customer_name, "Advance player")
        replay = self.client.post(url, data | {"advance": "50.00"})
        self.assertRedirects(replay, reverse("owner:booking_detail", args=[payment.booking_id]))
        self.assertEqual(Booking.objects.filter(customer_name="Advance player").count(), 1)
        self.client.force_login(self.staff)
        staff_url = reverse("staff:booking_manual")
        self.assertNotContains(self.client.get(staff_url), 'name="advance"')
        next_start = start + timedelta(hours=2)
        self.assertEqual(self.client.post(staff_url, data | {
            "start_at": next_start.isoformat(), "end_at": (next_start + timedelta(hours=1)).isoformat(),
        }).status_code, 302)
        self.assertEqual(Payment.objects.count(), 1)

    def test_finance_forms_deduplicate_replays_and_reject_wrong_action_tokens(self):
        expenses = reverse("owner:expense_create")
        data = self.expense_data()
        first = self.client.post(expenses, data)
        second = self.client.post(expenses, data)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.url, first.url)
        self.assertEqual(Expense.objects.count(), 1)
        payments = self.payment_url()
        payment_data = {"method": "cash", "amount": "20.00"}
        invalid = self.client.post(payments, payment_data | {"submission": data["submission"]})
        self.assertContains(invalid, "form is no longer valid")
        self.assertFalse(Payment.objects.exists())
        payment_data["submission"] = self.payment_token()
        self.assertEqual(self.client.post(payments, payment_data).status_code, 302)
        self.assertEqual(self.client.post(payments, payment_data).status_code, 302)
        self.assertEqual(Payment.objects.get().amount, Decimal("20.00"))
        self.assertEqual(self.client.post(payments, payment_data | {"submission": self.payment_token()}).status_code, 302)
        self.assertEqual(Payment.objects.count(), 2)

    def test_finance_permissions_include_server_side_filters_and_post_checks(self):
        expense = self.expense(facility=self.foreign.facility)
        self.assertEqual(self.client.get(reverse("owner:expense_detail", args=[expense.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("owner:expense_edit", args=[expense.pk]), self.expense_data()).status_code, 404)
        self.assertContains(self.client.post(reverse("owner:expense_create"), self.expense_data(
            facility=self.foreign.facility_id,
        )), "Select a valid choice")
        self.assertEqual(self.client.post(self.payment_url(self.other_booking), {"method": "cash", "amount": "1"}).status_code, 404)
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.owner)
        self.assertEqual(secure.get(self.payment_url()).status_code, 405)
        self.assertEqual(secure.post(self.payment_url()).status_code, 403)
        self.assertEqual(secure.post(reverse("owner:expense_create")).status_code, 403)
        payment = self.payment()
        payment.notes = "Internal reference 889"
        payment.save(update_fields=["notes"])
        for actor in (self.staff, self.customer):
            self.client.force_login(actor)
            self.assertEqual(self.client.get(reverse("owner:expenses")).status_code, 403)
            self.assertEqual(self.client.get(reverse("owner:operations_overview")).status_code, 403)
            self.assertEqual(self.client.post(self.payment_url(), {"method": "cash", "amount": "1"}).status_code, 403)
            with self.assertRaises(PermissionDenied):
                finance.record_payment(actor=actor, booking=self.booking, amount=Decimal("1"), method="cash")
        self.client.force_login(self.staff)
        staff_detail = self.client.get(reverse("staff:booking_detail", args=[self.booking.pk]))
        self.assertNotContains(staff_detail, "Payment history")
        self.assertNotContains(staff_detail, "Internal reference 889")
        self.assertEqual(self.client.get(reverse("staff:booking_detail", args=[self.other_booking.pk])).status_code, 404)
        self.client.force_login(self.customer)
        path = reverse("customer:booking_detail", args=[self.booking.pk])
        self.assertContains(self.client.get(path), "Partially paid")
        self.assertNotContains(self.client.get(path), "Internal reference 889")
        self.client.force_login(self.other_customer)
        self.assertEqual(self.client.get(path).status_code, 404)

    def test_overview_uses_three_date_bases_and_keeps_stock_and_maintenance_separate(self):
        day = timezone.localdate()
        midnight = datetime.combine(day, time.min, tzinfo=timezone.get_current_timezone())
        eligible = make_booking(self.turf, self.owner, start=midnight + timedelta(hours=1), total="120.00")
        cancelled = make_booking(self.turf, self.owner, start=midnight + timedelta(hours=2), status="cancelled")
        make_booking(self.turf, self.owner, start=midnight + timedelta(hours=3), status="pending")
        self.payment(booking=eligible, amount="30.00", when=midnight - timedelta(minutes=1))
        self.payment(booking=eligible, amount="50.00", when=midnight + timedelta(hours=1))
        self.payment(booking=eligible, amount="10.00", kind="refunded", when=midnight + timedelta(hours=2))
        self.payment(booking=cancelled, amount="20.00", when=midnight)
        self.payment(booking=self.other_booking, amount="999.00", when=midnight)
        self.expense(amount="12.00", category="Maintenance")
        self.expense(amount="8.00")
        self.expense(amount="900.00", facility=self.second)
        item = InventoryItem.objects.create(facility=self.turf.facility, name="Stock",
                                            cost_per_unit=Decimal("4.00"), unit="units")
        inventory.record_movement(actor=self.owner, item_id=item.pk, kind="purchase",
                                  quantity_change=3, unit_cost=Decimal("4.00"))
        maintenance.save_maintenance(actor=self.owner, turf_id=self.turf.pk, description="Repair",
                                     cost=Decimal("90.00"), start_at=midnight + timedelta(hours=5),
                                     end_at=midnight + timedelta(hours=6))
        result = self.client.get(reverse("owner:operations_overview"), {
            "date_from": day, "date_to": day, "facility": self.turf.facility_id,
        })
        self.assertEqual(result.context["figures"], {
            "booked": Decimal("120"), "outstanding": Decimal("50"), "received": Decimal("70"),
            "refunded": Decimal("10"), "collected": Decimal("60"), "expenses": Decimal("20"), "surplus": Decimal("40"),
        })
        self.assertEqual(result.context["maintenance_expenses"], Decimal("12"))
        self.assertEqual(result.context["totals"]["stock_value"], Decimal("12"))
        self.assertEqual(result.context["repairs"]["planned"], 1)
        self.assertEqual(Expense.objects.count(), 3)


class ConcurrentFinanceTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_concurrent_receipts_cannot_overpay(self):
        turf = make_booking_turf("race@finance.example")
        actor = turf.facility.owner
        booking = make_booking(turf, actor)
        barrier = Barrier(2, timeout=10)

        def submit(_):
            try:
                barrier.wait()
                return finance.record_payment(actor=actor, booking=booking, amount=Decimal("75.00"), method="cash").pk
            except ValidationError:
                return None
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, range(2)))
        self.assertEqual(results.count(None), 1)
        self.assertEqual(booking.payment_set.get().amount, Decimal("75.00"))

    @skipUnlessDBFeature("has_select_for_update")
    def test_concurrent_replays_save_one_receipt(self):
        turf = make_booking_turf("replay@finance.example")
        actor = turf.facility.owner
        booking = make_booking(turf, actor)
        barrier = Barrier(2, timeout=10)
        action = f"booking:{booking.pk}:payment"
        payload = {"method": "cash", "amount": "20", "submission": submission_token(actor, action)}
        path = reverse("owner:booking_payment", args=[booking.pk])

        def submit(_):
            try:
                browser = Client()
                browser.force_login(actor)
                barrier.wait()
                return browser.post(path, payload).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(submit, range(2))), [302, 302])
        self.assertEqual(booking.payment_set.get().amount, Decimal("20.00"))
