from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timezone
from decimal import Decimal
from io import StringIO
from threading import Barrier

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase

from accounts.models import User
from core.models import Facility, PricingRule, Turf
from core.services.pricing import LOCAL_ZONE, quote, replace_schedule, schedule_revision


def make_turf(email):
    owner = User.objects.create_user(email, role=User.Role.OWNER)
    facility = Facility.objects.create(owner=owner, name="Sports Club", address="Lahore")
    return Turf.objects.create(facility=facility, name="Cricket Pitch", sport=Turf.Sport.CRICKET,
                               hourly_price=Decimal("1200.00"))


def rule(name="Peak", *, weekday=None, start=10, end=11, price="2400.00", **fields):
    return PricingRule(name=name, weekday=weekday, start_time=time(start), end_time=time(end),
                       hourly_price=Decimal(price), **fields)


def local(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=LOCAL_ZONE)


class PricingServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.turf = make_turf("owner@example.com")

    def test_default_and_partial_hour(self):
        result = quote(self.turf, local(7, 9), local(7, 9, 15))
        self.assertEqual(result["currency"], "PKR")
        self.assertEqual(result["total"], Decimal("300.00"))
        self.assertIsNone(result["segments"][0]["rule_name"])

    def test_weekday_weekend_unrestricted_and_multiple_boundaries(self):
        replace_schedule(self.turf, [rule("Monday", weekday=0), rule("Saturday", weekday=5, price="3000"),
                                     rule("Any day", start=11, end=12, price="1800")])
        monday = quote(self.turf, local(7, 9, 30), local(7, 12, 30))
        self.assertEqual([item["rule_name"] for item in monday["segments"]], [None, "Monday", "Any day", None])
        self.assertEqual(monday["total"], Decimal("5400.00"))
        self.assertEqual(quote(self.turf, local(12, 10), local(12, 12))["total"], Decimal("4800.00"))
        self.assertEqual(quote(self.turf, local(8, 10), local(8, 12))["total"], Decimal("3000.00"))

    def test_midnight_and_validity_belong_to_start_day(self):
        saturday = date(2026, 12, 12)
        replace_schedule(self.turf, [rule("Saturday night", weekday=5, start=22, end=2,
                                          valid_from=saturday, valid_to=saturday),
                                     rule("Sunday morning", weekday=6, start=2, end=3)])
        result = quote(self.turf, local(12, 21, 30).astimezone(timezone.utc), local(13, 2, 30))
        self.assertEqual(result["total"], Decimal("11400.00"))
        self.assertEqual([item["rule_name"] for item in result["segments"]], [None, "Saturday night", "Sunday morning"])
        self.assertEqual(quote(self.turf, local(13, 0), local(13, 1))["total"], Decimal("2400.00"))
        self.assertEqual(quote(self.turf, local(6, 0), local(6, 1))["total"], Decimal("1200.00"))
        self.assertEqual(quote(self.turf, local(20, 0), local(20, 1))["total"], Decimal("1200.00"))

    def test_rounds_total_once_and_breakdown_adds_up(self):
        replace_schedule(self.turf, [rule("First", price="0.01"), rule("Second", start=11, end=12, price="0.01")])
        result = quote(self.turf, local(7, 10, 30), local(7, 11, 30))
        self.assertEqual(result["total"], Decimal("0.01"))
        self.assertEqual(sum(segment["amount"] for segment in result["segments"]), result["total"])

    def test_inactive_rules_and_other_turfs_do_not_apply(self):
        other = make_turf("other@example.com")
        replace_schedule(other, [rule()])
        replace_schedule(self.turf, [rule(is_active=False), rule("Active", weekday=0, price="1800")])
        self.assertEqual(quote(self.turf, local(7, 10), local(7, 11))["total"], Decimal("1800.00"))
        self.assertEqual(quote(self.turf, local(8, 10), local(8, 11))["total"], Decimal("1200.00"))
        self.assertEqual(quote(other, local(8, 10), local(8, 11))["total"], Decimal("2400.00"))

    def test_rejects_overlaps_and_preserves_existing_rows(self):
        replace_schedule(self.turf, [rule("Saved")])
        before = list(self.turf.pricingrule_set.values())
        saturday = date(2026, 12, 12)
        sunday = date(2026, 12, 13)
        for proposed in (
            [rule("Every day"), rule("Monday", weekday=0)],
            [rule("Overnight", weekday=5, start=22, end=2, valid_to=saturday),
             rule("Morning", weekday=6, start=1, end=3, valid_from=sunday)],
            [rule("Invalid", start=10, end=10)],
        ):
            with self.subTest(proposed=[item.name for item in proposed]), self.assertRaises(ValidationError):
                replace_schedule(self.turf, proposed)
            self.assertEqual(list(self.turf.pricingrule_set.values()), before)

    def test_adjacent_windows_and_disjoint_weekday_validity_combinations(self):
        saturday = date(2026, 12, 12)
        replace_schedule(self.turf, [rule("Overnight", weekday=5, start=22, end=2, valid_to=saturday),
                                     rule("Adjacent", weekday=6, start=2, end=3),
                                     rule("Later Sunday", weekday=6, start=1, end=2, valid_from=date(2026, 12, 14)),
                                     rule("Monday", weekday=0), rule("Tuesday", weekday=1)])
        self.assertEqual(self.turf.pricingrule_set.count(), 5)

    def test_quote_rejects_existing_ambiguous_rules(self):
        for item in (rule(), rule("Conflicting", weekday=0)):
            item.turf = self.turf
            item.save()
        with self.assertRaisesMessage(ValidationError, "Conflicting active pricing rules"):
            quote(self.turf, local(7, 10), local(7, 11))

    def test_invalid_quote_intervals(self):
        start = local(7, 10)
        for first, last in ((start, start), (start, local(7, 9)), (start.replace(tzinfo=None), start), (None, start)):
            with self.subTest(start=first, end=last), self.assertRaises(ValidationError):
                quote(self.turf, first, last)

    def test_reseeding_preserves_edited_demo_schedule(self):
        call_command("seed_demo", stdout=StringIO())
        demo_turf = Turf.objects.get(name="Cricket One")
        replace_schedule(demo_turf, [rule("Edited overnight rate", weekday=5, start=22, end=2)])
        call_command("seed_demo", stdout=StringIO())
        self.assertEqual(demo_turf.pricingrule_set.get().name, "Edited overnight rate")


class PricingConcurrencyTests(TransactionTestCase):
    def test_concurrent_replacements_serialize_and_reject_stale_schedule(self):
        turf = make_turf("concurrent@example.com")
        replace_schedule(turf, [rule("Original")])
        revision = schedule_revision(turf.pricingrule_set.all())
        ready = Barrier(2, timeout=10)

        def save(name):
            close_old_connections()
            try:
                target = Turf.objects.get(pk=turf.pk)
                ready.wait()
                replace_schedule(target, [rule(name)], expected_revision=revision)
            except ValidationError as error:
                return error.messages[0]
            finally:
                connections.close_all()
            return name

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save, ("First writer", "Second writer")))
        saved = turf.pricingrule_set.get().name
        self.assertIn(saved, ("First writer", "Second writer"))
        self.assertCountEqual(results, [saved, "This schedule changed while you were editing it. Reload before saving again."])
