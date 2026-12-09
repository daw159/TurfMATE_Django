from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase
from django.urls import get_resolver, reverse


class FoundationTests(SimpleTestCase):
    def test_homepage_assets(self):
        response = self.client.get(reverse("core:home"))
        self.assertContains(response, "Find Your Turf.")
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
