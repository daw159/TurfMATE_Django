from time import time
from unittest.mock import patch

from django.contrib.auth import SESSION_KEY
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import User


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AccountTests(TestCase):
    password = "River-Lantern-71!"
    new_password = "Saffron-Meteor-92!"

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.login_url = reverse("accounts:login")
        self.register_url = reverse("accounts:register")
        self.profile_url = reverse("accounts:profile")
        self.change_url = reverse("accounts:password_change")
        self.logout_url = reverse("accounts:logout")
        self.registration = {
            "name": "Example Person", "email": "PERSON@Example.test",
            "phone": "+92 300 1234567", "role": "customer",
            "password1": self.password, "password2": self.password,
        }

    def make_user(self, role="customer", **fields):
        return User.objects.create_user(
            f"{role}@example.test", self.password, name="Test Person", role=role, **fields,
        )

    def sign_in(self, user, **fields):
        return self.client.post(self.login_url, {
            "username": user.email.upper(), "password": self.password, **fields,
        })

    def test_register_customer_and_owner_and_reject_duplicate(self):
        for role in ("customer", "owner"):
            payload = {**self.registration, "role": role, "email": f"{role.upper()}@Example.test",
                       "is_staff": True, "is_superuser": True}
            response = self.client.post(self.register_url, payload)
            self.assertRedirects(response, self.login_url)
            user = User.objects.get(email=payload["email"].lower())
            self.assertEqual(user.email, payload["email"].lower())
            self.assertEqual(user.role, role)
            self.assertTrue(user.check_password(self.password))
            self.assertFalse(user.is_staff or user.is_superuser)
            response = self.client.post(self.register_url, {**payload, "email": user.email})
            self.assertIn("email", response.context["form"].errors)
        self.assertEqual(User.objects.count(), 2)

    def test_registration_rejects_invalid_fields_and_privileged_roles(self):
        for values in (
            {"role": "staff"}, {"role": "super_admin"}, {"email": "invalid"},
            {"name": " "}, {"phone": "junk"}, {"password2": "mismatched"},
            {"password1": "password", "password2": "password"},
        ):
            with self.subTest(values=values):
                response = self.client.post(self.register_url, {**self.registration, **values})
                self.assertTrue(response.context["form"].errors)
        self.assertFalse(User.objects.exists())

    def test_login_redirect_and_portal_permissions_for_each_role(self):
        for role in User.Role.values:
            with self.subTest(role=role):
                self.client = Client()
                portal = reverse("core:home" if role == User.Role.CUSTOMER else f"{role}:dashboard")
                if role != User.Role.CUSTOMER:
                    self.assertRedirects(self.client.get(portal), f"{self.login_url}?next={portal}")
                user = self.make_user(role)
                response = self.client.get(self.login_url)
                self.assertContains(response, 'type="email"')
                session = self.client.session
                old_key = session.session_key
                self.assertRedirects(
                    self.sign_in(user, next="https://example.test"), portal,
                )
                self.assertNotEqual(self.client.session.session_key, old_key)
                for other in set(User.Role.values) - {role, User.Role.CUSTOMER}:
                    self.assertEqual(self.client.get(reverse(f"{other}:dashboard")).status_code, 403)

    def test_customer_home_and_guest_navigation(self):
        home = reverse("core:home")
        catalog = reverse("customer:turfs")
        legacy = reverse("customer:dashboard")
        guest = self.client.get(home)
        self.assertContains(guest, f'href="{self.login_url}"')
        self.assertContains(guest, f'href="{self.register_url}">Register')
        self.assertContains(guest, "How It Works")
        self.assertNotContains(guest, f'href="{catalog}">Explore Turfs</a>')
        self.assertNotContains(guest, f'href="{self.profile_url}"')
        self.assertEqual(self.client.get(catalog).status_code, 200)
        self.assertRedirects(self.client.get(legacy), home)

        customer = self.make_user()
        self.assertRedirects(self.sign_in(customer), home)
        self.assertRedirects(self.client.get(legacy), home)
        self.assertRedirects(self.client.get(self.login_url), home)
        self.assertRedirects(self.client.get(self.register_url), home)
        page = self.client.get(home)
        self.assertContains(page, f'href="{catalog}">Explore Turfs</a>')
        self.assertContains(page, f'href="{self.profile_url}"')
        self.assertContains(page, f'method="post" action="{self.logout_url}"')
        for url in (self.register_url, self.login_url, legacy):
            self.assertNotContains(page, f'href="{url}"')

    def test_customer_password_change_takes_precedence_over_home(self):
        customer = self.make_user(must_change_password=True)
        self.assertRedirects(self.sign_in(customer), self.change_url)
        self.assertRedirects(self.client.get(reverse("customer:dashboard")), self.change_url)

    def test_invalid_and_inactive_logins_have_same_error(self):
        active = self.make_user()
        inactive = self.make_user("owner", is_active=False)
        bad_password = self.sign_in(active, password="incorrect")
        inactive_password = self.sign_in(inactive)
        self.assertEqual(
            bad_password.context["form"].non_field_errors(),
            inactive_password.context["form"].non_field_errors(),
        )
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.client.force_login(active)
        User.objects.filter(pk=active.pk).update(is_active=False)
        self.assertRedirects(
            self.client.get(self.profile_url), f"{self.login_url}?next={self.profile_url}",
        )
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_profile_updates_only_current_users_allowed_fields(self):
        user = self.make_user()
        other = self.make_user("owner")
        self.client.force_login(user)
        self.assertContains(self.client.get(self.profile_url), user.email)
        response = self.client.post(self.profile_url, {
            "name": "Updated Name", "phone": "0300-1234567", "email": other.email,
            "role": "super_admin", "id": other.pk,
        })
        self.assertRedirects(response, self.profile_url)
        user.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual((user.name, user.phone), ("Updated Name", "0300-1234567"))
        self.assertEqual((user.email, user.role, other.name), ("customer@example.test", "customer", "Test Person"))

    def test_forced_password_change_and_session_rotation(self):
        user = self.make_user("staff", must_change_password=True)
        self.assertRedirects(self.sign_in(user), self.change_url)
        self.assertRedirects(self.client.get(reverse("staff:dashboard")), self.change_url)
        self.assertRedirects(self.client.get(self.profile_url), self.change_url)
        payload = {"old_password": self.password, "new_password1": self.new_password,
                   "new_password2": self.new_password}
        response = self.client.post(self.change_url, {**payload, "old_password": "invalid"})
        self.assertIn("old_password", response.context["form"].errors)
        user.refresh_from_db()
        self.assertTrue(user.must_change_password)
        response = self.client.post(self.change_url, {**payload, "new_password2": "different"})
        self.assertIn("new_password2", response.context["form"].errors)
        old_key = self.client.session.session_key
        self.assertRedirects(self.client.post(self.change_url, payload), self.profile_url)
        user.refresh_from_db()
        self.assertFalse(user.must_change_password)
        self.assertTrue(user.check_password(self.new_password))
        self.assertNotEqual(self.client.session.session_key, old_key)
        self.assertEqual(self.client.get(reverse("staff:dashboard")).status_code, 200)

    def test_logout_requires_post_and_csrf(self):
        self.client = Client(enforce_csrf_checks=True)
        user = self.make_user()
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.logout_url).status_code, 405)
        for url in (self.logout_url, self.profile_url, self.change_url):
            self.assertEqual(self.client.post(url).status_code, 403)
        self.client.get(reverse("core:home"))
        token = self.client.cookies["csrftoken"].value
        self.assertRedirects(
            self.client.post(self.logout_url, {"csrfmiddlewaretoken": token}), reverse("core:home"),
        )
        self.assertNotIn(SESSION_KEY, self.client.session)
        for url in (self.register_url, self.login_url):
            self.assertEqual(self.client.post(url).status_code, 403)

    def test_logout_always_returns_each_role_to_the_public_homepage(self):
        home = reverse("core:home")
        for role in User.Role.values:
            with self.subTest(role=role):
                self.client.force_login(self.make_user(role))
                response = self.client.post(self.logout_url, {"next": self.profile_url}, follow=True)
                self.assertRedirects(response, home)
                self.assertFalse(response.wsgi_request.user.is_authenticated)
                self.assertNotIn(SESSION_KEY, self.client.session)
                self.assertTemplateUsed(response, "index.html")

    def test_inactivity_extends_on_activity_and_expires_at_limit(self):
        user = self.make_user()
        self.sign_in(user)
        now = int(time())
        session = self.client.session
        session["last_activity"] = now - 1799
        session.save()
        with patch("accounts.middleware.time", return_value=now):
            self.assertEqual(self.client.get(self.profile_url).status_code, 200)
            self.assertEqual(self.client.session["last_activity"], now)
        with patch("accounts.middleware.time", return_value=now + 1800):
            self.assertRedirects(
                self.client.get(self.profile_url), f"{self.login_url}?next={self.profile_url}",
            )
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_throttle_applies_across_sessions_and_ignores_forwarded_ip(self):
        with patch("accounts.views.time", return_value=3001) as clock:
            for _ in range(10):
                response = Client().post(self.login_url, {"username": "none@example.test", "password": "bad"})
                self.assertEqual(response.status_code, 200)
            response = Client().post(self.login_url, HTTP_X_FORWARDED_FOR="198.51.100.3")
            self.assertContains(response, "Too many sign-in attempts", status_code=429)
            self.assertEqual(response["Retry-After"], "299")
            self.assertEqual(Client().post(self.login_url, REMOTE_ADDR="198.51.100.3").status_code, 200)
            clock.return_value = 3300
            self.assertEqual(Client().post(self.login_url).status_code, 200)

    def test_account_forms_render_native_controls_and_preserve_field_feedback(self):
        login_page = self.client.get(self.login_url)
        self.assertContains(login_page, 'aria-controls="id_password"')
        self.assertContains(login_page, "Create an account")
        registration = self.client.get(self.register_url)
        self.assertContains(registration, 'name="role"', count=2)
        self.assertContains(registration, 'value="customer"')
        self.assertContains(registration, 'value="owner"')
        self.assertNotContains(registration, 'value="staff"')
        self.assertNotContains(registration, 'value="super_admin"')
        self.assertContains(registration, 'id="id_password1_helptext"')
        self.assertContains(registration, 'id="id_password2_helptext"')
        self.assertContains(registration, 'data-password-check="server"', count=2)

        invalid = self.client.post(self.register_url, {**self.registration, "role": "owner", "password2": "Different"})
        self.assertContains(invalid, 'id="id_password2_error"')
        self.assertContains(invalid, 'aria-invalid="true"')
        self.assertEqual(invalid.context["form"]["role"].value(), "owner")
        self.assertNotContains(invalid, self.password)
        self.assertFalse(User.objects.exists())

    @override_settings(AUTH_PASSWORD_VALIDATORS=[{
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 14},
    }])
    def test_password_requirements_use_the_configured_validator(self):
        self.assertContains(self.client.get(self.register_url), 'data-min-length="14"')
        self.client.force_login(self.make_user())
        self.assertContains(self.client.get(self.change_url), 'data-min-length="14"')

    def test_profile_and_password_controls_are_available_for_every_role(self):
        for role in User.Role:
            with self.subTest(role=role):
                user = self.make_user(role)
                self.client.force_login(user)
                profile = self.client.get(self.profile_url)
                self.assertContains(profile, f'class="auth-role-badge">{role.label}</span>')
                self.assertContains(profile, user.email)
                self.assertContains(profile, f'href="{self.change_url}"')
                password_page = self.client.get(self.change_url)
                for field in ("old_password", "new_password1", "new_password2"):
                    self.assertContains(password_page, f'aria-controls="id_{field}"')
                self.assertContains(password_page, "Back to profile")
