from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import Client, RequestFactory, SimpleTestCase
from django.urls import get_resolver, reverse
from django.views import defaults


class FoundationTests(SimpleTestCase):
    def test_homepage_assets(self):
        response = self.client.get(reverse("core:home"))
        self.assertContains(response, "Find and Book")
        self.assertContains(response, "Your Turf.")
        self.assertContains(response, 'href="#main-content"')
        for asset in ("css/style.css", "images/cricket.jpg", "images/football.jpg", "images/padel.jpg"):
            self.assertIsNotNone(finders.find(asset))
            self.assertContains(response, f"/static/{asset}")

    def test_namespaces(self):
        for name in ("accounts", "core", "customer", "owner", "staff", "super_admin"):
            self.assertIn(name, get_resolver().namespace_dict)

    def test_application_staff_is_separate_from_admin(self):
        user = get_user_model()(email="demo@example.test", role="staff", name="Demo")
        user.set_password("example-for-testing")
        self.assertTrue(user.check_password("example-for-testing"))
        self.assertFalse(user.is_staff)
        self.assertEqual(user.get_full_name(), "Demo")

    def test_public_error_templates_keep_status_codes_and_hide_internal_details(self):
        request = RequestFactory().get("/unavailable/")
        detail = RuntimeError("Private error detail")
        for response, status, heading in (
            (defaults.bad_request(request, detail), 400, "Request could not be read"),
            (defaults.permission_denied(request, detail), 403, "Access denied"),
            (self.client.get("/unavailable/"), 404, "Page not found"),
            (defaults.server_error(request), 500, "Something went wrong"),
        ):
            with self.subTest(status=status):
                self.assertContains(response, heading, status_code=status)
                self.assertContains(response, "Back to TurfMate", status_code=status)
                self.assertNotContains(response, "Private error detail", status_code=status)

    def test_missing_csrf_token_shows_recovery_instructions(self):
        response = Client(enforce_csrf_checks=True).post(reverse("accounts:login"))
        self.assertContains(response, "Open the form again and resubmit it.", status_code=403)
