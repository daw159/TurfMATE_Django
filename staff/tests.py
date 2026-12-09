from datetime import time, timedelta
from decimal import Decimal

from django.contrib.auth import SESSION_KEY
from django.core.exceptions import PermissionDenied
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core.models import Booking, Facility, PricingRule, StaffAssignment
from core.services.booking import change_status, create_booking
from core.test_booking import book_customer, make_booking_turf, next_saturday


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class StaffManagementTests(TestCase):
    password = "Emerald-Bridge-49!"

    @classmethod
    def setUpTestData(cls):
        cls.home = make_booking_turf("home@staff.example")
        cls.foreign = make_booking_turf("outside@staff.example")
        cls.owner = cls.home.facility.owner
        cls.second = Facility.objects.create(owner=cls.owner, name="Second venue", address="Court Road", approval_status="approved")
        cls.staff = User.objects.create_user("staff@staff.example", cls.password, name="Staff Sample", role=User.Role.STAFF)
        cls.grant = StaffAssignment.objects.create(facility=cls.home.facility, staff=cls.staff, assigned_by=cls.owner)
        cls.customer = User.objects.create_user("player@staff.example", name="Booking Sample")
        cls.start = next_saturday()
        cls.end = cls.start + timedelta(hours=2)
        cls.booking = book_customer(cls.customer, cls.home, cls.start, cls.end)
        cls.other_booking = book_customer(cls.customer, cls.foreign, cls.start, cls.end)

    def setUp(self):
        self.client.force_login(self.owner)
        self.create_url = reverse("owner:staff_create")
        self.edit_url = reverse("owner:staff_edit", args=[self.staff.pk])
        self.details_url = reverse("owner:staff_detail", args=[self.staff.pk])
        self.access_url = reverse("owner:staff_access", args=[self.staff.pk])

    def test_owner_provisions_and_staff_must_change_hashed_temporary_password(self):
        data = {"name": "New Staff", "email": "NEW@staff.example", "phone": "03001234567",
                "password1": self.password, "password2": self.password, "facilities": [self.home.facility_id],
                "role": "super_admin", "is_staff": "on", "is_superuser": "on"}
        self.assertContains(self.client.post(self.create_url, data | {"facilities": [self.foreign.facility_id]}),
                            "Select a valid choice")
        self.assertFalse(User.objects.filter(email="new@staff.example").exists())
        self.assertContains(self.client.post(self.create_url, data | {"password1": "password", "password2": "password"}),
                            "too common")
        response = self.client.post(self.create_url, data)
        member = User.objects.get(email="new@staff.example")
        self.assertRedirects(response, reverse("owner:staff_detail", args=[member.pk]))
        self.assertTrue(member.check_password(self.password))
        self.assertNotEqual(member.password, self.password)
        self.assertTrue(member.must_change_password)
        self.assertEqual(member.role, User.Role.STAFF)
        self.assertFalse(member.is_staff or member.is_superuser)
        self.assertEqual(member.assignments.get().assigned_by, self.owner)
        staff_client = Client()
        password_url = reverse("accounts:password_change")
        staff_client.get(reverse("accounts:login"))
        self.assertRedirects(staff_client.post(reverse("accounts:login"), {"username": member.email, "password": self.password}), password_url)
        self.assertRedirects(staff_client.get(reverse("staff:bookings")), password_url)
        new = "Granite-River-62!"
        self.assertRedirects(staff_client.post(password_url, {"old_password": self.password,
                             "new_password1": new, "new_password2": new}), reverse("accounts:profile"))
        self.assertContains(staff_client.get(reverse("staff:dashboard")), "Booking overview")
        staff_client.post(reverse("accounts:logout"))
        self.assertRedirects(staff_client.post(reverse("accounts:login"), {"username": member.email, "password": new}),
                             reverse("staff:dashboard"))

    def test_owner_edits_contacts_and_revokes_or_reactivates_existing_grants(self):
        data = {"name": "Edited Staff", "email": self.staff.email, "phone": "03001112222"}
        self.assertRedirects(self.client.post(self.edit_url, data | {"facilities": [self.second.pk]}), self.details_url)
        self.staff.refresh_from_db()
        self.grant.refresh_from_db()
        self.assertEqual((self.staff.name, self.staff.phone), ("Edited Staff", "03001112222"))
        self.assertFalse(self.grant.is_active)
        self.assertRedirects(self.client.post(self.edit_url, data | {"facilities": [self.home.facility_id]}), self.details_url)
        self.grant.refresh_from_db()
        self.assertTrue(self.grant.is_active)
        self.assertEqual(self.staff.assignments.count(), 2)
        self.assertEqual(self.client.get(self.access_url).status_code, 405)
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.owner)
        self.assertEqual(protected.post(self.access_url, {"action": "disable"}).status_code, 403)

    def test_shared_identity_and_cross_owner_grants_are_isolated(self):
        outsider = Client()
        outsider.force_login(self.foreign.facility.owner)
        for url in (self.details_url, self.edit_url):
            self.assertEqual(outsider.get(url).status_code, 404)
        self.assertEqual(outsider.post(self.access_url, {"action": "disable"}).status_code, 404)
        grant = StaffAssignment.objects.create(facility=self.foreign.facility, staff=self.staff, assigned_by=self.foreign.facility.owner)
        self.assertNotContains(self.client.get(self.details_url), self.foreign.facility.owner.email)
        self.client.post(self.edit_url, {"name": "Altered", "email": "changed@example.com", "phone": "03000000000",
                                        "facilities": [self.home.facility_id]})
        self.client.post(self.access_url, {"action": "disable"})
        self.staff.refresh_from_db()
        grant.refresh_from_db()
        self.assertEqual(self.staff.name, "Staff Sample")
        self.assertTrue(self.staff.is_active and grant.is_active)

    def test_owner_search_filters_and_counts(self):
        newcomer = User.objects.create_user("former@staff.example", name="Former worker", role=User.Role.STAFF)
        StaffAssignment.objects.create(staff=newcomer, facility=self.second, assigned_by=self.owner, is_active=False)
        foreign = User.objects.create_user("foreign@staff.example", role=User.Role.STAFF, name="Foreign Worker")
        StaffAssignment.objects.create(staff=foreign, facility=self.foreign.facility, assigned_by=self.foreign.facility.owner)
        url = reverse("owner:staff")
        home = self.client.get(url)
        self.assertContains(home, "All Facilities")
        self.assertContains(home, "All Staff")
        self.assertNotContains(home, foreign.email)
        response = self.client.get(url, {"status": "inactive", "facility": self.second.pk, "q": "former"})
        self.assertEqual(list(response.context["page"]), [newcomer])
        self.assertEqual(dict((status, count) for status, _, count in response.context["stats"]),
                         {"all": 2, "active": 1, "inactive": 1})
        self.assertEqual(len(self.client.get(url, {"facility": self.foreign.facility_id}).context["page"]), 0)

    def test_staff_operational_scope_and_existing_sessions_follow_grant_changes(self):
        staff_client = Client()
        staff_client.force_login(self.staff)
        dashboard = reverse("staff:dashboard")
        own_detail = reverse("staff:booking_detail", args=[self.booking.pk])
        other_detail = reverse("staff:booking_detail", args=[self.other_booking.pk])
        response = staff_client.get(dashboard)
        self.assertEqual(dict(response.context["stats"])["Pending requests"], 1)
        venue = reverse("staff:facilities")
        self.assertEqual(list(staff_client.get(venue).context["facilities"]), [self.home.facility])
        self.assertEqual(staff_client.get(other_detail).status_code, 404)
        for endpoint in ("turf_detail", "turf_availability", "turf_quote"):
            self.assertEqual(staff_client.get(reverse(f"customer:{endpoint}", args=[self.foreign.pk])).status_code, 404)
        self.assertEqual(staff_client.get(reverse("owner:staff")).status_code, 403)
        self.assertEqual(staff_client.post(self.edit_url, {"role": "owner"}).status_code, 403)
        staff_client.post(reverse("accounts:profile"), {"name": self.staff.name, "role": "owner"})
        self.staff.refresh_from_db()
        self.assertEqual(self.staff.role, User.Role.STAFF)
        self.client.post(self.access_url, {"action": "disable"})
        self.assertEqual(staff_client.get(own_detail).status_code, 404)
        self.assertEqual(dict(staff_client.get(dashboard).context["stats"])["Pending requests"], 0)
        self.client.post(self.access_url, {"action": "enable"})
        self.assertEqual(staff_client.get(own_detail).status_code, 200)
        Facility.objects.filter(pk=self.home.facility_id).update(approval_status="suspended")
        self.assertEqual(staff_client.get(own_detail).status_code, 404)
        User.objects.filter(pk=self.staff.pk).update(is_active=False)
        self.assertEqual(staff_client.get(dashboard).status_code, 302)
        self.assertNotIn(SESSION_KEY, staff_client.session)

    def test_staff_booking_lifecycle_uses_only_assigned_facilities(self):
        self.client.force_login(self.staff)
        detail = reverse("staff:booking_detail", args=[self.booking.pk])
        status = reverse("staff:booking_status", args=[self.booking.pk])
        self.assertEqual(self.client.post(reverse("staff:booking_status", args=[self.other_booking.pk]),
                                          {"status": "confirmed"}).status_code, 404)
        self.assertRedirects(self.client.post(status, {"status": "confirmed"}), detail)
        response = self.client.post(status, {"status": "rejected"}, follow=True)
        self.assertContains(response, "action is unavailable")
        self.assertRedirects(self.client.post(status, {"status": "completed"}), detail)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, "completed")
        self.assertNotContains(self.client.get(detail), "PKR 2400.00")
        start, end = self.start, self.end
        data = {"turf": self.home.pk, "customer_name": "Manual guest", "customer_phone": "03001234567",
                "source": "walk_in", "start_at": start.strftime("%Y-%m-%dT%H:%M"),
                "end_at": end.strftime("%Y-%m-%dT%H:%M"), "total_amount": "1"}
        quote = reverse("staff:booking_quote")
        manual = reverse("staff:booking_manual")
        self.assertEqual(self.client.get(quote, data | {"turf": self.foreign.pk}).status_code, 400)
        self.assertContains(self.client.post(manual, data | {"turf": self.foreign.pk}), "Select a valid choice")
        self.assertEqual(self.client.get(reverse("staff:booking_availability", args=[self.foreign.pk]),
                                         {"date": start.date()}).status_code, 404)
        self.assertEqual(self.client.get(reverse("staff:booking_availability", args=[self.home.pk]),
                                         {"date": start.date()}).status_code, 200)
        self.assertEqual(self.client.get(quote, data).json()["total"], "2400.00")
        self.assertEqual(self.client.post(manual, data).status_code, 302)
        booking = Booking.objects.get(customer_name="Manual guest")
        self.assertEqual((booking.status, booking.created_by, booking.total_amount),
                         ("confirmed", self.staff, Decimal("2400.00")))
        self.assertContains(self.client.post(manual, data), "booked or pending")
        StaffAssignment.objects.filter(pk=self.grant.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            change_status(actor=self.staff, booking=booking, status=Booking.Status.CANCELLED)
        with self.assertRaises(PermissionDenied):
            create_booking(actor=self.staff, turf=self.home, start_at=end, end_at=end + timedelta(hours=1),
                           source=Booking.Source.WALK_IN, customer_name="Guest", customer_phone="03001234567")

    def test_staff_can_reject_and_cancel_to_release_availability(self):
        self.client.force_login(self.staff)
        status = reverse("staff:booking_status", args=[self.booking.pk])
        self.assertEqual(self.client.post(status, {"status": "rejected"}).status_code, 302)
        booking = create_booking(actor=self.staff, turf=self.home, start_at=self.start, end_at=self.end,
                                 customer_name="Guest", customer_phone="03001234567", source=Booking.Source.PHONE)
        status = reverse("staff:booking_status", args=[booking.pk])
        self.assertEqual(self.client.post(status, {"status": "cancelled"}).status_code, 302)
        self.assertEqual(book_customer(self.customer, self.home, self.start, self.end).status, Booking.Status.PENDING)

    def test_facilities_and_pricing_page_is_read_only_and_scoped(self):
        self.home.status = "maintenance"
        self.home.capacity = 12
        self.home.save(update_fields=["status", "capacity"])
        archived = self.home.facility.turf_set.create(
            name="Hidden archived turf", sport="football", hourly_price=700, deleted_at=timezone.now(),
        )
        for turf, name, weekday, is_active in (
            (self.home, "Monday late rate", 0, True),
            (self.home, "Unrestricted rate", None, False),
            (self.foreign, "Foreign private rate", 6, True),
            (archived, "Hidden archived rate", 5, True),
        ):
            PricingRule.objects.create(
                turf=turf, name=name, weekday=weekday, start_time=time(22), end_time=time(2),
                hourly_price=Decimal("2200.00"), valid_from=self.start.date(), is_active=is_active,
            )
        url = reverse("staff:facilities")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.staff)
        response = self.client.get(url)
        for visible in ("Facilities &amp; Pricing", "Assigned Facilities Only", "Read Only", "Maintenance",
                        "Monday late rate", ">Monday<", ">Every day<", "22:00–02:00", "Ends next day", "2,200.00",
                        "Inactive", "These are pricing rules, not final booking quotes."):
            self.assertContains(response, visible)
        for hidden in ("Foreign private rate", "Hidden archived turf", "Hidden archived rate", reverse("owner:pricing")):
            self.assertNotContains(response, hidden)
        self.assertEqual(self.client.post(url).status_code, 405)
        StaffAssignment.objects.filter(pk=self.grant.pk).update(is_active=False)
        self.assertNotContains(self.client.get(url), "Monday late rate")
