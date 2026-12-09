from datetime import timedelta

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core.models import Booking, Facility, Turf


class CatalogTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("owner@example.test", name="Owner", role="owner")
        cls.other = User.objects.create_user("other@example.test", name="Other", role="owner")
        cls.admin = User.objects.create_user("admin@example.test", name="Reviewer", role="super_admin")
        cls.customer = User.objects.create_user("customer@example.test", name="Customer")
        cls.facility = Facility.objects.create(
            owner=cls.owner, name="Lake Arena", address="Lake Road", city="Lahore",
            approval_status="approved",
        )
        cls.foreign = Facility.objects.create(owner=cls.other, name="Foreign Arena", address="Market")
        cls.turf = Turf.objects.create(facility=cls.facility, name="Cricket Pitch", sport="cricket", hourly_price=1200)

    def facility_data(self, **fields):
        return {"name": self.facility.name, "address": self.facility.address, "city": "Lahore",
                "is_active": "on", **fields}

    def turf_data(self, **fields):
        return {"facility": self.facility.pk, "name": "New Turf", "sport": "padel",
                "hourly_price": "1600.50", "status": "active", **fields}

    def test_owner_creation_and_edit_only_allowed_fields(self):
        self.client.force_login(self.owner)
        create = reverse("owner:facilities_create")
        self.assertContains(self.client.get(create), "Add facility")
        self.assertRedirects(self.client.post(create, self.facility_data(
            name="New Arena", owner=self.other.pk, approval_status="approved",
        )), reverse("owner:facilities"))
        new = Facility.objects.get(name="New Arena")
        self.assertEqual((new.owner_id, new.approval_status), (self.owner.pk, "pending"))
        edit = reverse("owner:facilities_edit", args=[self.facility.pk])
        self.assertRedirects(self.client.post(edit, self.facility_data(description="New description")), reverse("owner:facilities"))
        self.facility.refresh_from_db()
        self.assertEqual((self.facility.description, self.facility.approval_status), ("New description", "approved"))
        self.assertContains(self.client.post(edit, self.facility_data(address=" ")), "This field is required.")

    def test_turf_validation_and_owner_scoping(self):
        self.client.force_login(self.owner)
        create = reverse("owner:turfs_create")
        self.assertContains(self.client.get(create), "Lake Arena")
        self.assertNotContains(self.client.get(create), "Foreign Arena")
        for invalid in ({"facility": self.foreign.pk}, {"hourly_price": "-1"}, {"capacity": 0}, {"sport": "unknown"}):
            with self.subTest(invalid=invalid):
                response = self.client.post(create, self.turf_data(**invalid))
                self.assertTrue(response.context["form"].errors)
        self.assertRedirects(self.client.post(create, self.turf_data()), reverse("owner:turfs"))
        turf = Turf.objects.get(name="New Turf")
        edit = reverse("owner:turfs_edit", args=[turf.pk])
        self.assertRedirects(self.client.post(edit, self.turf_data(
            facility=self.foreign.pk, name="Updated Turf",
        )), reverse("owner:turfs"))
        turf.refresh_from_db()
        self.assertEqual((turf.facility_id, turf.name), (self.facility.pk, "Updated Turf"))

    def test_cross_owner_and_role_access_and_csrf(self):
        self.client.force_login(self.other)
        for endpoint, pk in (("facilities", self.facility.pk), ("turfs", self.turf.pk)):
            self.assertEqual(self.client.get(reverse(f"owner:{endpoint}_edit", args=[pk])).status_code, 404)
            self.assertEqual(self.client.post(
                reverse(f"owner:{endpoint}_archive", args=[pk]), {"action": "archive"},
            ).status_code, 404)
        self.assertEqual(self.client.get(reverse("super_admin:facilities")).status_code, 403)
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse("owner:facilities")).status_code, 403)
        self.assertEqual(Client().get(reverse("owner:facilities")).status_code, 302)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.owner)
        archive = reverse("owner:facilities_archive", args=[self.facility.pk])
        self.assertEqual(csrf_client.get(archive).status_code, 405)
        self.assertEqual(csrf_client.post(archive, {"action": "archive"}).status_code, 403)

    def test_review_and_material_changes(self):
        review_url = reverse("super_admin:facility_review", args=[self.facility.pk])
        edit_url = reverse("owner:facilities_edit", args=[self.facility.pk])
        self.client.force_login(self.owner)
        self.client.post(edit_url, self.facility_data(name="Renamed Arena"))
        self.facility.refresh_from_db()
        self.assertEqual(self.facility.approval_status, "pending")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("super_admin:facilities")), "Renamed Arena")
        self.assertContains(self.client.get(review_url), "Renamed Arena")
        old_version = self.facility.updated_at.isoformat()
        self.facility.address = "Changed Road"
        self.facility.save(update_fields=["address"])
        self.assertContains(self.client.post(review_url, {
            "version": old_version, "decision": "approved",
        }), "This facility changed")
        for decision, reason in (("rejected", "Verify address"), ("approved", ""), ("suspended", "Closed")):
            self.facility.refresh_from_db()
            version = self.facility.updated_at.isoformat()
            if reason:
                self.assertContains(self.client.post(review_url, {
                    "version": version, "decision": decision,
                }), "Enter a reason")
            self.assertRedirects(self.client.post(review_url, {
                "version": version, "decision": decision, "reason": reason,
            }), reverse("super_admin:facilities"))
            self.facility.refresh_from_db()
            self.assertEqual((self.facility.approval_status, self.facility.reviewer_id, self.facility.review_reason),
                             (decision, self.admin.pk, reason))
            self.assertIsNotNone(self.facility.reviewed_at)
        self.facility.owner = self.other
        self.facility.save(update_fields=["owner"])
        self.facility.refresh_from_db()
        self.assertEqual((self.facility.approval_status, self.facility.reviewer_id), ("pending", None))

    def test_archive_and_restore_preserve_booking_and_hide_catalog(self):
        start = timezone.now()
        booking = Booking.objects.create(
            turf=self.turf, customer=self.customer, created_by=self.customer, customer_name="Customer",
            customer_phone="0000000", start_at=start, end_at=start + timedelta(hours=1),
            status="confirmed", total_amount=1200, source="online",
        )
        self.client.force_login(self.owner)
        for kind, item, detail in (
            ("facilities", self.facility, "facility_detail"), ("turfs", self.turf, "turf_detail"),
        ):
            archive = reverse(f"owner:{kind}_archive", args=[item.pk])
            detail_url = reverse(f"customer:{detail}", args=[item.pk])
            self.assertEqual(self.client.get(detail_url).status_code, 200)
            self.client.post(archive, {"action": "archive"})
            self.assertEqual(self.client.get(detail_url).status_code, 404)
            self.assertEqual(self.client.get(reverse("customer:turf_detail", args=[self.turf.pk])).status_code, 404)
            self.assertContains(self.client.get(reverse(f"owner:{kind}") + "?view=archived"), item.name)
            self.client.post(archive, {"action": "restore"})
            self.assertEqual(self.client.get(detail_url).status_code, 200)
        booking.refresh_from_db()
        self.assertEqual(booking.turf_id, self.turf.pk)

    def test_public_visibility_and_search(self):
        list_url = reverse("customer:turfs")
        self.assertContains(self.client.get(list_url, {"q": "Lahore", "sport": "cricket"}), self.turf.name)
        self.assertNotContains(self.client.get(list_url, {"sport": "padel"}), self.turf.name)
        self.assertContains(self.client.get(reverse("customer:facilities")), self.facility.name)
        self.assertNotContains(self.client.get(reverse("customer:facilities")), self.foreign.name)
        detail = reverse("customer:turf_detail", args=[self.turf.pk])
        for fields in ({"approval_status": "pending"}, {"approval_status": "rejected"},
                       {"approval_status": "suspended"}, {"is_active": False}):
            Facility.objects.filter(pk=self.facility.pk).update(approval_status="approved", is_active=True)
            Facility.objects.filter(pk=self.facility.pk).update(**fields)
            self.assertNotContains(self.client.get(list_url), self.turf.name)
            self.assertEqual(self.client.get(detail).status_code, 404)
        Facility.objects.filter(pk=self.facility.pk).update(is_active=True)
        for status in ("inactive", "maintenance"):
            Turf.objects.filter(pk=self.turf.pk).update(status=status)
            self.assertEqual(self.client.get(detail).status_code, 404)

    def test_owner_dashboard_counts_only_current_records_owned_by_user(self):
        Facility.objects.create(owner=self.owner, name="Pending", address="Road")
        archived = Facility.objects.create(
            owner=self.owner, name="Archived", address="Road",
            approval_status="approved", deleted_at=timezone.now(),
        )
        for facility, deleted_at in ((archived, None), (self.foreign, None), (self.facility, timezone.now())):
            Turf.objects.create(
                facility=facility, name="Hidden turf", sport="padel", hourly_price=1000, deleted_at=deleted_at,
            )
        self.client.force_login(self.owner)
        response = self.client.get(reverse("owner:dashboard"))
        self.assertEqual(
            [response.context[key] for key in ("facility_count", "turf_count", "pending_count", "approved_count")],
            [2, 1, 1, 1],
        )
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse("owner:dashboard")).status_code, 403)

    def test_management_workspaces_use_only_their_own_navigation(self):
        staff = User.objects.create_user("staff@example.test", name="Staff", role="staff")
        for user, routes, nav in (
            (self.owner, ("owner:dashboard", "owner:facilities", "owner:turfs"), "Owner navigation"),
            (self.admin, ("super_admin:dashboard", "super_admin:facilities"), "Super Admin navigation"),
            (staff, ("staff:dashboard",), "Staff navigation"),
        ):
            self.client.force_login(user)
            for route in (*routes, "accounts:profile", "accounts:password_change"):
                with self.subTest(role=user.role, route=route):
                    response = self.client.get(reverse(route))
                    self.assertContains(response, f'aria-label="{nav}"')
                    self.assertNotContains(response, 'class="site-header"')
                    self.assertContains(response, f'method="post" action="{reverse("accounts:logout")}"')
                    self.assertContains(response, 'name="csrfmiddlewaretoken"')
                    self.assertContains(response, reverse("accounts:profile"))
            catalog = self.client.get(reverse("customer:turfs"))
            self.assertContains(catalog, 'class="site-header"')
            self.assertNotContains(catalog, 'class="sidebar"')
            self.assertContains(catalog, 'class="catalog-grid"')
            self.assertContains(catalog, 'class="catalog-card"')
