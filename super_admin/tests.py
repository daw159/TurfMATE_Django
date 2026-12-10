from datetime import timedelta

from django.contrib.auth import SESSION_KEY
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core.models import Booking, Facility, StaffAssignment, Turf
from core.permissions import staff_facilities
from core.services.booking import create_booking, eligible_turfs


class AccountManagementTests(TestCase):
    password = "Arena-pass-493!"

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(
            "admin@example.test", name="Platform Admin", role=User.Role.SUPER_ADMIN,
        )
        cls.owner = User.objects.create_user(
            "arena@example.test", cls.password, name="Arena Owner", role=User.Role.OWNER, phone="03008881234",
        )
        cls.other_owner = User.objects.create_user(
            "other@example.test", name=cls.owner.name, role=User.Role.OWNER, is_active=False,
        )
        cls.customer = User.objects.create_user("player@example.test", cls.password, name="Turf Player")
        cls.staff = User.objects.create_user("staff@example.test", name="Desk Staff", role=User.Role.STAFF)
        cls.facility = Facility.objects.create(
            owner=cls.owner, name="Approved Arena", approval_status=Facility.ApprovalStatus.APPROVED,
        )
        Facility.objects.create(owner=cls.owner, name="Pending Arena")
        Facility.objects.create(
            owner=cls.owner, name="Archived Arena", deleted_at=timezone.now(),
            approval_status=Facility.ApprovalStatus.APPROVED,
        )
        Facility.objects.create(owner=cls.other_owner, name="Different Arena")
        cls.turf = Turf.objects.create(
            facility=cls.facility, name="Main Pitch", sport=Turf.Sport.CRICKET, hourly_price=1000,
        )
        cls.assignment = StaffAssignment.objects.create(
            facility=cls.facility, staff=cls.staff, assigned_by=cls.owner,
        )

    def setUp(self):
        self.client.force_login(self.admin)
        self.owners_url = reverse("super_admin:owners")
        self.users_url = reverse("super_admin:users")

    def test_owner_listing_counts_and_facility_link_use_owner_id(self):
        response = self.client.get(self.owners_url, {"status": "active", "role": "customer"})
        self.assertEqual(
            [(row.pk, row.facility_count, row.approved_count) for row in response.context["page"]],
            [(self.owner.pk, 2, 1)],
        )
        facility_url = reverse("super_admin:facilities", query={"owner": self.owner.pk})
        self.assertContains(response, f'href="{facility_url}"')
        facilities = self.client.get(facility_url)
        self.assertEqual({row.name for row in facilities.context["page"]}, {"Approved Arena", "Pending Arena"})
        self.assertEqual(self.client.get(facility_url, {"owner": "invalid"}).status_code, 404)

    def test_search_on_each_field_and_combined_role_and_status(self):
        for term in ("  arena owner  ", "ARENA@EXAMPLE", "8881234"):
            for url in (self.owners_url, self.users_url):
                with self.subTest(term=term, url=url):
                    response = self.client.get(url, {"q": term, "status": "active"})
                    self.assertEqual(list(response.context["page"]), [self.owner])
        response = self.client.get(self.users_url, {"role": "owner", "status": "inactive"})
        self.assertEqual(list(response.context["page"]), [self.other_owner])
        self.assertContains(self.client.get(self.users_url, {"q": "missing"}), "No accounts match these filters")
        self.assertEqual(set(self.client.get(self.users_url).context["page"]), {
            self.admin, self.customer, self.owner, self.other_owner, self.staff,
        })

    def test_pagination_keeps_filters(self):
        User.objects.bulk_create([
            User(email=f"batch{number}@example.test", name="Batch Owner", role=User.Role.OWNER)
            for number in range(27)
        ])
        response = self.client.get(self.owners_url, {"q": "Batch", "status": "active"})
        self.assertEqual(len(response.context["page"]), 25)
        self.assertContains(response, "?q=Batch&amp;status=active&amp;page=2")
        second = self.client.get(self.owners_url, {"q": "Batch", "status": "active", "page": "2"})
        self.assertEqual(len(second.context["page"]), 2)

    def test_only_super_admin_can_list_or_change_accounts(self):
        urls = (self.owners_url, self.users_url)
        action = reverse("super_admin:user_status", args=[self.customer.pk])
        guest = Client()
        for url in urls:
            self.assertRedirects(guest.get(url), reverse("accounts:login", query={"next": url}))
        for account in (self.customer, self.owner, self.staff):
            self.client.force_login(account)
            for url in urls:
                self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(action, {"status": "inactive"}).status_code, 403)

    def test_status_requires_post_csrf_and_valid_value(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        action = reverse("super_admin:user_status", args=[self.customer.pk])
        self.assertEqual(client.get(action).status_code, 405)
        self.assertEqual(client.post(action, {"status": "inactive"}).status_code, 403)
        client.get(self.users_url)
        token = client.cookies["csrftoken"].value
        self.assertEqual(client.post(action, {"status": "invalid"}, HTTP_X_CSRFTOKEN=token).status_code, 400)
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.is_active)
        self.assertEqual(client.post(action, {"status": "inactive"}, HTTP_X_CSRFTOKEN=token).status_code, 302)
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_active)

    def test_protected_accounts_and_owner_status_endpoint_scope(self):
        other_admin = User.objects.create_user(
            "other-admin@example.test", name="Other Admin", role=User.Role.SUPER_ADMIN, is_active=False,
        )
        technical_admin = User.objects.create_superuser(
            "technical@example.test", name="Technical Admin", role=User.Role.CUSTOMER,
        )
        response = self.client.get(self.users_url, {"role": "super_admin"})
        self.assertContains(response, "Protected", count=2)
        self.assertNotContains(response, "data-confirm")
        for account, status in ((self.admin, "inactive"), (other_admin, "active"), (technical_admin, "inactive")):
            for route in ("super_admin:user_status", "super_admin:owner_status"):
                with self.subTest(account=account.email, route=route):
                    original_status = account.is_active
                    response = self.client.post(reverse(route, args=[account.pk]), {"status": status})
                    self.assertEqual(response.status_code, 403)
                    account.refresh_from_db()
                    self.assertEqual(account.is_active, original_status)
        response = self.client.post(reverse("super_admin:owner_status", args=[self.customer.pk]), {"status": "inactive"})
        self.assertEqual(response.status_code, 403)

    def test_user_deactivation_blocks_login_and_ends_an_active_session(self):
        player = Client()
        profile_url = reverse("accounts:profile")
        player.force_login(self.customer)
        action = reverse("super_admin:user_status", args=[self.customer.pk], query={"role": "customer"})
        self.assertRedirects(self.client.post(action, {"status": "inactive"}), f"{self.users_url}?role=customer")
        self.assertRedirects(player.get(profile_url), reverse("accounts:login", query={"next": profile_url}))
        self.assertNotIn(SESSION_KEY, player.session)
        credentials = {"username": self.customer.email, "password": self.password}
        self.assertEqual(player.post(reverse("accounts:login"), credentials, REMOTE_ADDR="192.0.2.21").status_code, 200)
        self.assertNotIn(SESSION_KEY, player.session)
        self.assertEqual(self.client.post(action, {"status": "active"}).status_code, 302)
        self.assertNotIn(SESSION_KEY, player.session)
        self.assertEqual(player.post(reverse("accounts:login"), credentials, REMOTE_ADDR="192.0.2.21").status_code, 302)
        self.assertIn(SESSION_KEY, player.session)

    def test_owner_deactivation_blocks_facilities_and_staff_access_and_preserves_records(self):
        start = timezone.now() + timedelta(days=3)
        booking_data = {
            "actor": self.customer, "turf": self.turf, "customer_phone": "03009991234",
            "source": Booking.Source.ONLINE,
        }
        booked = create_booking(**booking_data, start_at=start, end_at=start + timedelta(hours=1))
        action = reverse("super_admin:owner_status", args=[self.owner.pk])
        self.assertRedirects(self.client.post(action, {"status": "inactive"}), self.owners_url)
        self.assertFalse(eligible_turfs().filter(pk=self.turf.pk).exists())
        self.assertFalse(staff_facilities(self.staff).exists())
        self.assertTrue(User.objects.get(pk=self.staff.pk).is_active)
        with self.assertRaisesMessage(ValidationError, "currently unavailable"):
            create_booking(
                **booking_data, start_at=start + timedelta(hours=2), end_at=start + timedelta(hours=3),
            )
        self.facility.refresh_from_db()
        self.assignment.refresh_from_db()
        booked.refresh_from_db()
        self.assertEqual(self.facility.approval_status, Facility.ApprovalStatus.APPROVED)
        self.assertTrue(self.facility.is_active)
        self.assertTrue(self.assignment.is_active)
        self.assertEqual(booked.status, Booking.Status.PENDING)
        self.assertRedirects(self.client.post(action, {"status": "active"}), self.owners_url)
        self.assertTrue(eligible_turfs().filter(pk=self.turf.pk).exists())
        self.assertTrue(staff_facilities(self.staff).filter(pk=self.facility.pk).exists())
