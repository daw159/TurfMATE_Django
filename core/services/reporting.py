"""Count records and prepare numbers for report charts."""

from calendar import day_name
from datetime import UTC, date, datetime, time, timedelta

from django.db.models import Case, Count, DateTimeField, ExpressionWrapper, F, Value, When
from django.db.models.functions import ExtractIsoWeekDay

from core.services.pricing import LOCAL_ZONE


def midnight(day):
    """Get midnight at the start of the day in Karachi."""
    return datetime.combine(day, time.min, tzinfo=LOCAL_ZONE)


def in_period(rows, field, start, end, *, date_field=False):
    """Keep records dated on or between the first and last days."""
    if date_field:
        return rows.filter(**{f"{field}__range": (start, end)})
    return rows.filter(**{f"{field}__gte": midnight(start), f"{field}__lt": midnight(end + timedelta(days=1))})


def breakdown(rows, field, choices):
    """Count records for each choice, even when the count is zero."""
    counts = dict(rows.order_by().values(field).annotate(total=Count("pk")).values_list(field, "total"))
    return [(label, counts.get(key, 0)) for key, label in choices]


def weekday_counts(rows, start):
    """Count bookings by day of the week in Karachi."""
    counts = [0] * 7
    if start >= date(2010, 1, 1):
        local = ExpressionWrapper(F("start_at") + timedelta(hours=5), output_field=DateTimeField())
        weekdays = rows.order_by().values(day=ExtractIsoWeekDay(local, tzinfo=UTC)).annotate(total=Count("pk"))
        for row in weekdays:
            counts[row["day"] - 1] = row["total"]
    else:
        # Older Karachi dates can have a different offset.
        for starts_at in rows.order_by().values_list("start_at", flat=True).iterator():
            counts[starts_at.astimezone(LOCAL_ZONE).weekday()] += 1
    return list(zip(day_name, counts))


def trend_periods(start, end):
    """Split the date range into days, weeks, or months based on its length."""
    days = (end - start).days + 1
    if days <= 45:
        while start <= end:
            yield start, start + timedelta(days=1), start.strftime("%d %b")
            start += timedelta(days=1)
    elif days <= 210:
        start -= timedelta(days=start.weekday())
        while start <= end:
            stop = start + timedelta(days=7)
            yield start, stop, start.strftime("%d %b")
            start = stop
    else:
        start = start.replace(day=1)
        while start <= end:
            stop = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
            yield start, stop, start.strftime("%b %y")
            start = stop


def trend(rows, field, periods, aggregate=None, *, date_field=False):
    # Use local boundaries even on MySQL servers without installed time zone tables.
    """Count records or add up a chosen value for each part of the date range."""
    buckets = Case(*(When(**{
        f"{field}__gte": start if date_field else midnight(start),
        f"{field}__lt": stop if date_field else midnight(stop),
        "then": Value(index),
    }) for index, (start, stop, _) in enumerate(periods)))
    totals = dict(rows.order_by().values(bucket=buckets).annotate(
        total=aggregate if aggregate is not None else Count("pk"),
    ).values_list("bucket", "total"))
    return [(label, totals.get(index, 0)) for index, (_, _, label) in enumerate(periods)]


def chart(title, values, suffix=""):
    """Set bar sizes by comparing each value with the largest value by size."""
    values = list(values)
    maximum = max((abs(value) for _, value in values), default=0) or 1
    return title, [(label, value, round(abs(value) * 100 / maximum)) for label, value in values], suffix


def line_chart(title, series):
    """Set the points and labels for a line chart."""
    labels = [label for label, _, _ in series[0][1]]
    amounts = [value for _, data, _ in series for _, value, _ in data]
    low, high = min([0, *amounts]), max([0, *amounts])
    width = max(420, len(labels) * 48)
    step = (width - 64) / max(1, len(labels) - 1)

    def y(value):
        """Turn a value into its height on the chart."""
        return 138 - round(122 * (value - low) / (high - low or 1))

    ticks = [(32 + round(index * step), label) for index, label in enumerate(labels)]
    lines = []
    for (label, data, _), color in zip(series, ("#216e48", "#3374a6", "#a45822")):
        points = [(x, y(value), value, date_label) for (x, date_label), (_, value, _) in zip(ticks, data)]
        lines.append((label, color, " ".join(f"{x},{height}" for x, height, _, _ in points), points))
    return title, width, ticks, y(0), lines, series[0][2]


def donut_chart(title, values):
    """Set the colors and sizes of the parts in a ring chart."""
    colors = ("#d5963c", "#368abc", "#b84c43", "#479066", "#74828c")
    total = sum(value for _, value in values)
    start = 0
    gradient, legend = [], []
    for (label, value), color in zip(values, colors):
        end = start + value
        if value:
            gradient.append(f"{color} {100 * start / total:.3f}% {100 * end / total:.3f}%")
        legend.append((label, value, color))
        start = end
    background = f"conic-gradient({', '.join(gradient)})" if gradient else "#e5eee7"
    return title, background, total, legend
