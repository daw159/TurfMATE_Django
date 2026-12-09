from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from core.models import Booking
from core.services.pricing import quote, schedule_revision
from core.test_pricing import local, make_turf, rule


class OwnerPricingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.turf = make_turf("owner@example.com")
        cls.foreign_turf = make_turf("other@example.com")
        cls.customer = User.objects.create_user("customer@example.com", role=User.Role.CUSTOMER)

    def setUp(self):
        self.client.force_login(self.turf.facility.owner)
        self.schedule_url = reverse("owner:pricing_schedule", args=[self.turf.pk])

    def submit(self, *rows, **extra):
        rules = list(self.turf.pricingrule_set.all())
        data = {
            "action": "save", "revision": schedule_revision(rules),
            "rules-TOTAL_FORMS": len(rows), "rules-INITIAL_FORMS": len(rules), **extra,
        }
        for index, row in enumerate(rows):
            values = {"name": "Saturday night", "weekday": "5", "start_time": "22:00",
                      "end_time": "02:00", "hourly_price": "2400.00", "is_active": "on", **row}
            data.update({f"rules-{index}-{field}": value for field, value in values.items()})
        return self.client.post(self.schedule_url, data)

    def test_owner_can_create_edit_deactivate_activate_remove_and_preview(self):
        response = self.client.get(reverse("owner:pricing"))
        self.assertContains(response, self.schedule_url)
        self.assertContains(response, "PKR 1200.00")
        self.assertRedirects(self.submit({}), self.schedule_url)
        self.assertEqual(self.turf.pricingrule_set.get().name, "Saturday night")
        self.assertRedirects(self.submit({"name": "Weekend night"}), self.schedule_url)
        self.assertRedirects(self.submit({"is_active": ""}), self.schedule_url)
        self.assertFalse(self.turf.pricingrule_set.get().is_active)
        self.assertRedirects(self.submit({"name": "Weekend night"}), self.schedule_url)
        response = self.client.post(self.schedule_url, {
            "action": "preview", "preview-start_at": "2026-12-12T23:30", "preview-end_at": "2026-12-13T00:30",
        })
        self.assertContains(response, "Total PKR 2400.00")
        self.assertContains(response, "Weekend night")
        self.assertFalse(Booking.objects.exists())
        self.assertRedirects(self.submit({"DELETE": "on"}), self.schedule_url)
        self.assertFalse(self.turf.pricingrule_set.exists())

    def test_conflicts_invalid_fields_and_stale_submissions_preserve_schedule(self):
        self.assertRedirects(self.submit({}), self.schedule_url)
        saved = self.turf.pricingrule_set.get()
        for candidate, message in (
            ({"name": "Sunday", "weekday": "6", "start_time": "01:00", "end_time": "03:00"}, "overlap"),
            ({"name": "Invalid rate", "hourly_price": "-1.00"}, "greater than or equal to 0"),
        ):
            self.assertContains(self.submit({}, candidate), message)
        self.assertContains(self.submit({"name": "Stale"}, revision="0"), "changed while you were editing")
        self.assertContains(self.submit({}, **{"rules-INITIAL_FORMS": 0}), "does not match the saved schedule")
        self.assertEqual(self.turf.pricingrule_set.get().pk, saved.pk)

    def test_owner_scope_role_and_csrf_protect_pricing(self):
        foreign_url = reverse("owner:pricing_schedule", args=[self.foreign_turf.pk])
        self.assertNotContains(self.client.get(reverse("owner:pricing")), foreign_url)
        self.assertEqual(self.client.get(foreign_url).status_code, 404)
        self.assertEqual(self.client.post(foreign_url, {"action": "save", "turf_id": self.turf.pk}).status_code, 404)
        self.assertEqual(self.client.post(foreign_url, {"action": "preview"}).status_code, 404)
        self.assertRedirects(self.submit({}, turf_id=self.foreign_turf.pk), self.schedule_url)
        self.assertFalse(self.foreign_turf.pricingrule_set.exists())

        secured = Client(enforce_csrf_checks=True)
        secured.force_login(self.turf.facility.owner)
        self.assertEqual(secured.post(self.schedule_url, {"action": "save"}).status_code, 403)

        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(self.schedule_url).status_code, 403)
        self.assertEqual(self.client.post(self.schedule_url, {"action": "preview"}).status_code, 403)

    def test_archived_records_are_excluded(self):
        self.turf.facility.deleted_at = timezone.now()
        self.turf.facility.save(update_fields=["deleted_at"])
        self.assertNotContains(self.client.get(reverse("owner:pricing")), self.schedule_url)
        self.assertEqual(self.client.get(self.schedule_url).status_code, 404)

    def submit_weekly(self, *rows, weekend_days=("4", "5", "6"), **extra):
        data = {
            "action": "save_weekly", "revision": schedule_revision(self.turf.pricingrule_set.all()),
            "weekend_days": weekend_days, "slots-TOTAL_FORMS": len(rows), "slots-INITIAL_FORMS": 0, **extra,
        }
        for index, row in enumerate(rows):
            slot = {"name": "Late Night", "start_time": "23:00", "end_time": "03:00",
                    "weekday_price": "1800.00", "weekend_price": "2400.00", **row}
            data.update({f"slots-{index}-{field}": value for field, value in slot.items()})
        return self.client.post(self.schedule_url, data)

    def test_weekly_defaults_are_drafts_and_turf_picker_is_scoped(self):
        url = reverse("owner:pricing")
        response = self.client.get(url)
        self.assertContains(response, "Advanced Pricing Rules")
        self.assertContains(response, "Sports Club — Cricket Pitch (base: PKR 1200.00/hr)")
        self.assertEqual(tuple(response.context["weekend"].initial["weekend_days"]), (4, 5, 6))
        self.assertEqual([slot["name"] for slot in response.context["slots"].initial],
                         ["Morning", "Afternoon", "Evening / Maghrib", "Night Peak", "Late Night", "Before Sunrise"])
        self.assertFalse(self.turf.pricingrule_set.exists())
        self.assertRedirects(self.client.get(url, {"turf": self.turf.pk}), self.schedule_url)
        self.assertEqual(self.client.get(url, {"turf": self.foreign_turf.pk}).status_code, 404)

    def test_weekly_schedule_preserves_manual_rule_and_attributes_overnight_rates(self):
        manual = rule("Schedule: Manual morning", start=8, end=9, turf=self.turf)
        manual.save()
        self.assertRedirects(self.submit_weekly({}, weekend_days=("5",)), self.schedule_url)
        generated = self.turf.pricingrule_set.exclude(pk=manual.pk).order_by("weekday")
        self.assertEqual([item.weekday for item in generated], list(range(7)))
        self.assertEqual([str(item.hourly_price) for item in generated], ["1800.00"] * 5 + ["2400.00", "1800.00"])
        self.assertEqual(str(quote(self.turf, local(13, 0), local(13, 1))["total"]), "2400.00")
        self.assertEqual(str(quote(self.turf, local(12, 0), local(12, 1))["total"]), "1800.00")
        manual.refresh_from_db()
        self.assertTrue(manual.is_active)
        self.assertEqual(manual.name, "Schedule: Manual morning")

    def test_weekly_conflicts_and_invalid_days_leave_all_rules_intact(self):
        manual = rule("Existing overnight", weekday=5, start=23, end=2, turf=self.turf)
        manual.save()
        rows = ({}, {"name": "Nonconflicting morning", "start_time": "08:00", "end_time": "09:00"})
        self.assertContains(self.submit_weekly(*rows), "overlap")
        self.assertContains(self.submit_weekly(*rows, weekend_days=("7",)), "valid choice")
        self.assertContains(self.submit_weekly(*rows, revision="0"), "changed while you were editing")
        self.assertEqual(list(self.turf.pricingrule_set.values_list("pk", flat=True)), [manual.pk])
        self.assertEqual(self.client.post(reverse("owner:pricing_schedule", args=[self.foreign_turf.pk]),
                                          {"action": "save_weekly"}).status_code, 404)
