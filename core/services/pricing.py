"""Set turf prices and work out the cost of a booking."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from itertools import combinations
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from core.models import PricingRule, Turf


LOCAL_ZONE = ZoneInfo("Asia/Karachi")
DAY = timedelta(days=1)
MICROSECOND = timedelta(microseconds=1)
HOUR_MICROSECONDS = Decimal(3_600_000_000)
CENT = Decimal("0.01")


def _window(rule, day):
    """Get the start and end for this rule on one day, even if it ends after midnight."""
    start = datetime.combine(day, rule.start_time)
    end = datetime.combine(day, rule.end_time)
    if rule.end_time < rule.start_time:
        end = end + DAY if day < date.max else datetime.max
    return start, end


def _overlap(first, second):
    """Check if two price rules can apply at the same time."""
    anchor = date(2000, 1, 3)
    first_start, first_end = _window(first, anchor)
    for offset in (-1, 0, 1):
        # Compare the second window starting the day before, on, or after the first.
        second_start, second_end = _window(second, anchor + timedelta(days=offset))
        if first_start >= second_end or second_start >= first_end:
            continue
        weekday = first.weekday
        if second.weekday is not None:
            second_on_first_day = (second.weekday - offset) % 7
            if weekday is not None and weekday != second_on_first_day:
                continue
            weekday = second_on_first_day

        # Compare dates on the first window's start-day axis.
        earliest = max((first.valid_from or date.min).toordinal(),
                       (second.valid_from or date.min).toordinal() - offset)
        latest = min((first.valid_to or date.max).toordinal(),
                     (second.valid_to or date.max).toordinal() - offset)
        if weekday is not None:
            earliest += (weekday - (earliest - 1)) % 7
        if earliest <= latest:
            return True
    return False


def schedule_revision(rules):
    """Use saved rule IDs to tell if the prices changed while the owner was editing."""
    return ",".join(str(pk) for pk in sorted(rule.pk for rule in rules))


def weekly_rules(slots, weekend_days):
    """Make one rule per day for each time slot, using weekday or weekend prices."""
    weekend_days = set(weekend_days)
    return [
        PricingRule(name=slot["name"], weekday=day, start_time=slot["start_time"], end_time=slot["end_time"],
                    hourly_price=slot["weekend_price"] if day in weekend_days else slot["weekday_price"])
        for slot in slots
        for day in range(7)
    ]


@transaction.atomic
def replace_schedule(turf, rules, *, expected_revision=None, preserve_existing=False):
    """Check for price rules that use the same time, then add or replace the rules."""
    locked_turf = Turf.objects.select_for_update().get(pk=turf.pk)
    current = list(PricingRule.objects.select_for_update().filter(turf=locked_turf))
    if expected_revision is not None and schedule_revision(current) != expected_revision:
        raise ValidationError("This schedule changed while you were editing it. Reload before saving again.")

    rules = list(rules)
    for rule in rules:
        if rule.pk is not None or rule.turf_id not in (None, locked_turf.pk):
            raise ValidationError("Submit new rule rows for this turf's schedule.")
        rule.full_clean(exclude=["turf"])

    proposed = current + rules if preserve_existing else rules
    for first, second in combinations((rule for rule in proposed if rule.is_active), 2):
        if _overlap(first, second):
            raise ValidationError("Active rules ‘%(first)s’ and ‘%(second)s’ overlap. Adjust a window or deactivate a rule.",
                                  params={"first": first.name, "second": second.name})

    for rule in rules:
        rule.turf = locked_turf
    if not preserve_existing:
        PricingRule.objects.filter(turf=locked_turf).delete()
    PricingRule.objects.bulk_create(rules)


def quote(turf, start_at, end_at):
    """Work out the total price in rupees and show the cost for each part of the booking."""
    if any(not isinstance(value, datetime) or timezone.is_naive(value) for value in (start_at, end_at)):
        raise ValidationError("Supply timezone-aware start and end times.")
    try:
        start = start_at.astimezone(UTC)
        end = end_at.astimezone(UTC)
        first_day = start.astimezone(LOCAL_ZONE).date().toordinal()
        last_day = end.astimezone(LOCAL_ZONE).date().toordinal()
    except OverflowError as error:
        raise ValidationError("Supply times representable in Asia/Karachi.") from error
    if end <= start:
        raise ValidationError("End must be after start.")

    rules = list(PricingRule.objects.filter(turf=turf, is_active=True))
    windows = []
    if rules:
        for ordinal in range(max(1, first_day - 1), last_day + 1):
            day = date.fromordinal(ordinal)
            for rule in rules:
                if ((rule.weekday is not None and rule.weekday != day.weekday())
                        or (rule.valid_from and day < rule.valid_from)
                        or (rule.valid_to and day > rule.valid_to)):
                    continue
                window_start, window_end = _window(rule, day)
                window_start = max(start, window_start.replace(tzinfo=LOCAL_ZONE).astimezone(UTC))
                window_end = min(end, window_end.replace(tzinfo=LOCAL_ZONE).astimezone(UTC))
                if window_start < window_end:
                    windows.append((window_start, window_end, rule))

    segments = []
    base_rate = Decimal(str(turf.hourly_price))
    numerator = total = Decimal("0.00")

    def add_segment(begin, finish, rule):
        """Add the cost for this part and round it so all parts add up to the total."""
        nonlocal numerator, total
        rate = rule.hourly_price if rule else base_rate
        numerator += rate * ((finish - begin) // MICROSECOND)
        # Differences between rounded running totals make the displayed amounts add up.
        next_total = (numerator / HOUR_MICROSECONDS).quantize(CENT, rounding=ROUND_HALF_UP)
        segments.append({
            "start_at": begin.astimezone(LOCAL_ZONE), "end_at": finish.astimezone(LOCAL_ZONE),
            "hourly_price": rate, "amount": next_total - total,
            "rule_name": rule.name if rule else None,
        })
        total = next_total

    cursor = start
    for begin, finish, rule in sorted(windows, key=lambda window: window[0]):
        if begin < cursor:
            raise ValidationError("Conflicting active pricing rules apply to this interval. Resolve the overlaps before quoting.")
        if cursor < begin:
            add_segment(cursor, begin, None)
        add_segment(begin, finish, rule)
        cursor = finish
    if cursor < end:
        add_segment(cursor, end, None)
    return {"currency": "PKR", "total": total, "segments": segments}
