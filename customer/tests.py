from datetime import timedelta
from decimal import Decimal

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core.models import Booking, Turf
from core.services.booking import change_status
from core.services.pricing import LOCAL_ZONE
from core.test_booking import book_customer, make_booking_turf, next_saturday


class CustomerBookingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.turf = make_booking_turf("owner@customer.example")
        cls.customer = User.objects.create_user("player@customer.example", role=User.Role.CUSTOMER, name="Player")
        cls.other = User.objects.create_user("other@customer.example", role=User.Role.CUSTOMER, name="Other Player")
        cls.start = next_saturday()
        cls.end = cls.start + timedelta(hours=2)

    def setUp(self):
        self.client.force_login(self.customer)
        self.data = {
            "start_at": self.start.strftime("%Y-%m-%dT%H:%M"),
            "end_at": self.end.strftime("%Y-%m-%dT%H:%M"),
            "customer_phone": "0300-1234567",
        }
        self.book_url = reverse("customer:book", args=[self.turf.pk])

    def test_customer_preview_and_history_ignore_client_price_and_customer(self):
        quote_url = reverse("customer:turf_quote", args=[self.turf.pk])
        self.assertEqual(self.client.get(quote_url, self.data).json()["total"], "2400.00")
        Turf.objects.filter(pk=self.turf.pk).update(hourly_price=1500)
        response = self.client.post(self.book_url, self.data | {"total_amount": "1.00", "customer": self.other.pk})
        booking = Booking.objects.get()
        self.assertEqual(booking.total_amount, Decimal("3000.00"))
        self.assertEqual(booking.customer_id, self.customer.pk)
        detail_url = reverse("customer:booking_detail", args=[booking.pk])
        self.assertRedirects(response, detail_url, fetch_redirect_response=False)
        self.assertContains(self.client.get(detail_url), "Booking requested")
        self.assertContains(self.client.get(detail_url), "0300-1234567")
        history = self.client.get(reverse("customer:bookings"))
        self.assertContains(history, detail_url)
        self.assertContains(history, "Pending")
        other = book_customer(self.other, self.turf, self.end, self.end + timedelta(hours=1))
        other_url = reverse("customer:booking_detail", args=[other.pk])
        self.assertNotContains(self.client.get(reverse("customer:bookings")), other_url)
        self.assertEqual(self.client.get(other_url).status_code, 404)

    def test_public_slots_use_status_and_expose_no_contact_information(self):
        visitor = Client()
        url = reverse("customer:turf_availability", args=[self.turf.pk])
        data = {"date": self.end.date().isoformat()}
        before = visitor.get(url, data)
        self.assertEqual(len(before.json()["slots"]), 24)
        self.assertEqual(before.json()["slots"][0]["status"], "available")
        booking = book_customer(self.other, self.turf, self.start, self.end)
        pending = visitor.get(url, data)
        self.assertEqual(pending.json()["slots"][0]["status"], "pending")
        self.assertNotContains(pending, booking.customer_phone)
        self.assertNotContains(pending, self.other.name)
        self.assertIn("no-store", pending.headers["Cache-Control"])
        change_status(actor=self.turf.facility.owner, booking=booking, status=Booking.Status.CONFIRMED)
        self.assertEqual(visitor.get(url, data).json()["slots"][0]["status"], "booked")
        past = timezone.localdate(timezone=LOCAL_ZONE) - timedelta(days=1)
        self.assertTrue(all(slot["status"] == "past" for slot in visitor.get(url, {"date": past}).json()["slots"]))
        self.assertEqual(visitor.get(url, {"date": "invalid"}).status_code, 400)

    def test_home_shows_only_the_signed_in_customers_upcoming_reservations(self):
        own = book_customer(self.customer, self.turf, self.start, self.end)
        other = book_customer(self.other, self.turf, self.end, self.end + timedelta(hours=1))
        url = reverse("core:home")
        response = self.client.get(url)
        self.assertContains(response, "Upcoming reservations")
        self.assertContains(response, reverse("customer:booking_detail", args=[own.pk]))
        self.assertNotContains(response, reverse("customer:booking_detail", args=[other.pk]))
        self.assertContains(response, 'class="site-footer"')
        self.assertNotContains(Client().get(url), "Upcoming reservations")
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_duplicate_conflict_invalid_quote_and_permissions(self):
        book_customer(self.other, self.turf, self.start, self.end)
        quote_url = reverse("customer:turf_quote", args=[self.turf.pk])
        self.assertEqual(self.client.get(quote_url, self.data).status_code, 400)
        self.assertEqual(self.client.get(quote_url, {"start_at": "invalid"}).status_code, 400)
        self.assertContains(self.client.post(self.book_url, self.data), "booked or pending")
        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(self.client.get(self.book_url).status_code, 405)
        self.client.force_login(self.turf.facility.owner)
        self.assertEqual(self.client.post(self.book_url, self.data).status_code, 403)
        self.assertEqual(self.client.get(reverse("customer:bookings")).status_code, 403)
        visitor = Client()
        self.assertEqual(visitor.get(reverse("customer:bookings")).status_code, 302)
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.customer)
        self.assertEqual(protected.post(self.book_url, self.data).status_code, 403)

    def test_archived_turfs_are_hidden_from_public_booking_endpoints(self):
        Turf.objects.filter(pk=self.turf.pk).update(deleted_at=timezone.now())
        for name in ("turf_detail", "turf_availability", "turf_quote"):
            self.assertEqual(self.client.get(reverse(f"customer:{name}", args=[self.turf.pk])).status_code, 404)
        self.assertEqual(self.client.post(self.book_url, self.data).status_code, 404)
