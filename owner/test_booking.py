from datetime import timedelta
from decimal import Decimal

from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import User
from core.models import Booking, Facility, Turf
from core.test_booking import book_customer, make_booking_turf, next_saturday


class OwnerBookingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.turf = make_booking_turf("owner@owner-booking.example")
        cls.foreign_turf = make_booking_turf("foreign@owner-booking.example")
        cls.customer = User.objects.create_user("player@owner-booking.example", role=User.Role.CUSTOMER, name="Player")
        cls.start = next_saturday()
        cls.end = cls.start + timedelta(hours=2)

    def setUp(self):
        self.owner = self.turf.facility.owner
        self.client.force_login(self.owner)
        self.data = {
            "turf": self.turf.pk, "start_at": self.start.strftime("%Y-%m-%dT%H:%M"),
            "end_at": self.end.strftime("%Y-%m-%dT%H:%M"), "customer_name": "Walk-in player",
            "customer_phone": "03001234567", "source": Booking.Source.WALK_IN,
            "total_amount": "1", "customer": self.customer.pk,
        }

    def test_manual_booking_and_scoped_quote(self):
        manual_url = reverse("owner:booking_manual")
        quote_url = reverse("owner:booking_quote")
        self.assertEqual(self.client.get(quote_url, self.data).json()["total"], "2400.00")
        foreign = self.data | {"turf": self.foreign_turf.pk}
        self.assertEqual(self.client.get(quote_url, foreign).status_code, 400)
        self.assertContains(self.client.post(manual_url, foreign), "Select a valid choice")
        self.assertContains(self.client.post(manual_url, self.data | {"source": "online"}), "Select a valid choice")
        self.assertFalse(Booking.objects.exists())
        response = self.client.post(manual_url, self.data)
        booking = Booking.objects.get()
        self.assertRedirects(response, reverse("owner:booking_detail", args=[booking.pk]))
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(booking.total_amount, Decimal("2400.00"))
        self.assertEqual(booking.created_by, self.owner)
        self.assertIsNone(booking.customer_id)
        self.assertContains(self.client.post(manual_url, self.data), "booked or pending")

    def test_owner_can_filter_and_transition_only_owned_bookings(self):
        booking = book_customer(self.customer, self.turf, self.start, self.end)
        foreign = book_customer(self.customer, self.foreign_turf, self.start, self.end)
        owner_list = reverse("owner:bookings")
        detail = reverse("owner:booking_detail", args=[booking.pk])
        foreign_detail = reverse("owner:booking_detail", args=[foreign.pk])
        foreign_status = reverse("owner:booking_status", args=[foreign.pk])
        status_url = reverse("owner:booking_status", args=[booking.pk])
        response = self.client.get(owner_list, {"date_from": self.end.date(), "status": "pending", "turf": self.turf.pk})
        self.assertContains(response, detail)
        self.assertNotContains(response, foreign_detail)
        self.assertNotContains(self.client.get(owner_list, {"status": "confirmed"}), detail)
        self.assertEqual(self.client.get(foreign_detail).status_code, 404)
        self.assertEqual(self.client.post(foreign_status, {"status": "confirmed"}).status_code, 404)
        self.assertEqual(self.client.get(status_url).status_code, 405)
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.owner)
        self.assertEqual(protected.post(status_url, {"status": "confirmed"}).status_code, 403)
        response = self.client.post(status_url, {"status": "completed"}, follow=True)
        self.assertContains(response, "action is unavailable")
        self.assertRedirects(self.client.post(status_url, {"status": "confirmed"}), detail)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertRedirects(self.client.post(status_url, {"status": "cancelled"}), detail)
        replacement = book_customer(self.customer, self.turf, self.start, self.end)
        self.client.post(reverse("owner:booking_status", args=[replacement.pk]), {"status": "rejected"})
        replacement.refresh_from_db()
        self.assertEqual(replacement.status, Booking.Status.REJECTED)
        foreign.refresh_from_db()
        self.assertEqual(foreign.status, Booking.Status.PENDING)

    def test_other_roles_cannot_manage_bookings(self):
        booking = book_customer(self.customer, self.turf, self.start, self.end)
        for role in (User.Role.CUSTOMER, User.Role.STAFF, User.Role.SUPER_ADMIN):
            user = User.objects.create_user(f"{role}@unauthorized.example", role=role)
            self.client.force_login(user)
            for name in ("bookings", "booking_manual", "booking_quote"):
                self.assertEqual(self.client.get(reverse(f"owner:{name}")).status_code, 403)
            self.assertEqual(self.client.post(reverse("owner:booking_status", args=[booking.pk]),
                                              {"status": "confirmed"}).status_code, 403)


class OwnerBookingListTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.first = make_booking_turf("list-owner@example.com")
        cls.owner = cls.first.facility.owner
        facility = Facility.objects.create(owner=cls.owner, name="Second Grounds", address="South Road")
        cls.second = Turf.objects.create(facility=facility, name="Center Court", sport=Turf.Sport.PADEL, hourly_price=900)
        cls.other_turf = Turf.objects.create(
            facility=cls.first.facility, name="West Pitch", sport=Turf.Sport.FOOTBALL, hourly_price=1500,
        )
        cls.foreign = make_booking_turf("other-list-owner@example.com")
        cls.foreign.facility.name = "Private Grounds"
        cls.foreign.facility.save()
        cls.start = next_saturday()
        cls.pending = cls.add_booking(cls.first, Booking.Status.PENDING, 0)
        cls.confirmed = cls.add_booking(cls.first, Booking.Status.CONFIRMED, 3)
        cls.completed = cls.add_booking(cls.second, Booking.Status.COMPLETED, 6)
        cls.cancelled = cls.add_booking(cls.other_turf, Booking.Status.CANCELLED, 9)
        cls.rejected = cls.add_booking(cls.second, Booking.Status.REJECTED, 12)
        cls.second_pending = cls.add_booking(cls.second, Booking.Status.PENDING, 15)
        cls.add_booking(cls.foreign, Booking.Status.PENDING, 18)
        cls.foreign_booking = cls.add_booking(cls.foreign, Booking.Status.CANCELLED, 21)

    @classmethod
    def add_booking(cls, turf, status, hours):
        start = cls.start + timedelta(hours=hours)
        return Booking.objects.create(
            turf=turf, created_by=turf.facility.owner, status=status, source=Booking.Source.WALK_IN,
            customer_name=f"Booking contact {hours}", customer_phone="03001234567", total_amount=1200,
            start_at=start, end_at=start + timedelta(hours=2),
        )

    def setUp(self):
        self.client.force_login(self.owner)
        self.url = reverse("owner:bookings")

    @staticmethod
    def booking_ids(response):
        return [booking.pk for booking in response.context["page"]]

    def test_defaults_and_clear_filters_show_all_owned_bookings_in_descending_order(self):
        expected = [row.pk for row in (
            self.second_pending, self.rejected, self.cancelled, self.completed, self.confirmed, self.pending,
        )]
        response = self.client.get(self.url)
        self.assertEqual(self.booking_ids(response), expected)
        self.assertContains(response, 'value="" selected>All Facilities')
        self.assertContains(response, 'value="" selected>All Turfs')
        self.assertEqual(self.booking_ids(self.client.get(self.url, {"facility": "", "turf": "", "status": "all"})), expected)
        filtered = self.client.get(self.url, {"status": "confirmed"})
        self.assertContains(filtered, f'href="{self.url}">Clear Filters</a>')
        self.assertEqual(self.booking_ids(self.client.get(self.url)), expected)
        self.assertNotContains(response, "Private Grounds")
        self.assertNotContains(response, reverse("owner:booking_detail", args=[self.foreign_booking.pk]))
        end = self.pending.end_at
        self.assertContains(response, f"to {end.day} {end:%b %Y, %H:%M}")

    def test_facility_and_turf_filters_are_independent_and_reject_mismatched_or_foreign_ids(self):
        response = self.client.get(self.url, {"facility": self.first.facility_id, "turf": ""})
        self.assertEqual(self.booking_ids(response), [self.cancelled.pk, self.confirmed.pk, self.pending.pk])
        field_turfs = response.context["filters"].fields["turf"].queryset
        self.assertCountEqual(field_turfs.values_list("pk", flat=True), [self.first.pk, self.other_turf.pk])
        response = self.client.get(self.url, {"turf": self.second.pk})
        self.assertEqual(self.booking_ids(response), [self.second_pending.pk, self.rejected.pk, self.completed.pk])
        for params in (
            {"facility": self.first.facility_id, "turf": self.second.pk},
            {"facility": self.foreign.facility_id}, {"turf": self.foreign.pk},
        ):
            with self.subTest(params=params):
                response = self.client.get(self.url, params)
                self.assertEqual(self.booking_ids(response), [])
                self.assertContains(response, "Select a valid choice")

    def test_all_status_tabs_query_real_bookings_and_summary_ignores_table_filters(self):
        expected = {
            "pending": [self.second_pending.pk, self.pending.pk], "confirmed": [self.confirmed.pk],
            "completed": [self.completed.pk], "cancelled": [self.cancelled.pk], "rejected": [self.rejected.pk],
        }
        for status, booking_ids in expected.items():
            with self.subTest(status=status):
                response = self.client.get(self.url, {"status": status})
                self.assertEqual(self.booking_ids(response), booking_ids)
                self.assertContains(response, f'?status={status}" aria-current="page"')
                self.assertEqual({value: count for value, _, count in response.context["summary"]},
                                 {"pending": 2, "confirmed": 1, "completed": 1, "cancelled": 1})

        date_filter = (self.start + timedelta(days=1)).date().isoformat()
        params = {"facility": self.first.facility_id, "turf": self.first.pk, "date_from": date_filter,
                  "date_to": date_filter, "status": "pending", "page": 7}
        response = self.client.get(self.url, params)
        self.assertEqual(self.booking_ids(response), [self.pending.pk])
        self.assertContains(response, f"facility={self.first.facility_id}&amp;turf={self.first.pk}&amp;"
                                     f"date_from={date_filter}&amp;date_to={date_filter}&amp;status=confirmed")
        self.assertNotContains(response, "page=7")
        self.assertEqual(self.booking_ids(self.client.get(self.url, params | {"status": "all"})),
                         [self.confirmed.pk, self.pending.pk])

    def test_pagination_keeps_filters_and_does_not_reset_owner_counts(self):
        for hours in range(22, 47):
            self.add_booking(self.first, Booking.Status.PENDING, hours)
        params = {"facility": self.first.facility_id, "turf": self.first.pk, "status": "pending"}
        first = self.client.get(self.url, params)
        self.assertEqual(len(self.booking_ids(first)), 24)
        self.assertContains(first, f"facility={self.first.facility_id}&amp;turf={self.first.pk}&amp;status=pending&amp;page=2")
        second = self.client.get(self.url, params | {"page": 2})
        self.assertEqual(len(self.booking_ids(second)), 2)
        self.assertIn(self.pending.pk, self.booking_ids(second))
        self.assertEqual(first.context["summary"], second.context["summary"])
