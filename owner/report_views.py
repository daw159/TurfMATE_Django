import csv
from datetime import date, datetime
from decimal import Decimal
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db.models import Count, DecimalField, F, Q, Sum
from django.http import Http404, HttpResponseBadRequest, StreamingHttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from accounts.models import User
from core.models import Booking, Expense, InventoryItem, InventoryTransaction, MaintenanceRecord, Payment
from core.permissions import role_required
from core.report_forms import OwnerReportForm
from core.services.finance import (
    BOOKED_STATUSES, ZERO, expense_statistics, overview_statistics, owner_facilities, payment_net,
    payment_totals, with_payment_balances,
)
from core.services.inventory import LOW_STOCK, inventory_statistics
from core.services.pricing import LOCAL_ZONE
from core.services.reporting import breakdown, chart, donut_chart, in_period, line_chart, trend, trend_periods, weekday_counts

from .report_pdf import statement_pdf


TABS = {
    "overview": "Reports Overview", "bookings": "Booking Reports", "financial": "Financial Reports",
    "inventory": "Inventory & Maintenance Reports", "export": "Export & Custom Reports",
}
EXPORTS = {
    "financial": "Financial Summary", "bookings": "Booking Reservations", "payments": "Payments and Refunds",
    "expenses": "Expense History", "inventory": "Inventory Snapshot", "stock": "Stock Transactions",
    "maintenance": "Maintenance History",
}
BOOKING_COLUMNS = ("Booking", "Customer", "Facility", "Turf", "Start (PKT)", "End (PKT)",
                   "Status", "Source", "Booking value (PKR)")
EXPORT_NOTES = {
    "financial": (
        "Booking value uses scheduled start dates and includes confirmed and completed bookings. "
        "Booking detail shows payments and refunds from all dates. Outstanding applies to confirmed and completed bookings. "
        "Payment transactions use payment dates, including payments for bookings outside the reporting period. "
        "Expenses use expense dates. Net cash after expenses is net collections less recorded facility expenses."
    ),
    "inventory": "The inventory snapshot shows current stock. Date filters apply to stock transactions.",
    "maintenance": "Costs come from turf maintenance records. Recorded cash expenses appear in Expense History.",
}


def booking_row(row):
    """Get the booking details that go in one report row."""
    return (row.pk, row.customer_name, row.turf.facility.name, row.turf.name, row.start_at, row.end_at,
            row.get_status_display(), row.get_source_display(), row.total_amount)


def financial_metrics(bookings, payments, expenses, *, statement=False):
    """Add up booking values, payments, refunds, and costs for the report."""
    totals = overview_statistics(bookings, payments, expenses)
    booked = totals["booked"]
    paid_share = max(ZERO, (booked - totals["outstanding"]) * 100 / booked) if booked else ZERO
    return [
        ("Confirmed and completed booking value" if statement else "Booking revenue", booked),
        ("Actual payments received (gross)" if statement else "Gross receipts", totals["received"]),
        ("Refunds paid" if statement else "Refunds", totals["refunded"]),
        ("Net collections" if statement else "Net payments collected", totals["collected"]),
        ("Current outstanding balance" if statement else "Outstanding balance", totals["outstanding"]),
        ("Recorded facility expenses", totals["expenses"]),
        ("Net cash after recorded expenses" if statement else "Cash surplus / deficit", totals["surplus"]),
    ], paid_share


def export_table(kind, bookings, payments, expenses, items, stock, maintenance):
    """Get the column names, rows, and values for the chosen download."""
    if kind == "bookings":
        return BOOKING_COLUMNS, bookings, booking_row
    if kind == "payments":
        return ("Payment", "Booking", "Facility", "Turf", "Paid at (PKT)", "Kind", "Method", "Amount (PKR)"), payments, (
            lambda row: (row.pk, row.booking_id, row.booking.turf.facility.name, row.booking.turf.name,
                         row.paid_at, row.get_kind_display(), row.get_method_display(), row.amount)
        )
    if kind == "expenses":
        return expense_export(expenses)
    if kind == "inventory":
        return ("Item", "Facility", "Category", "Quantity", "Unit", "Reorder level", "Unit cost (PKR)", "Active"), items, (
            lambda row: (row.name, row.facility.name, row.category, row.quantity, row.unit, row.reorder_level,
                         row.cost_per_unit, "Yes" if row.is_active else "No")
        )
    if kind == "stock":
        return ("Item", "Facility", "Date (PKT)", "Movement", "Quantity change", "Actual unit cost (PKR)", "Notes"), stock, (
            lambda row: (row.item.name, row.item.facility.name, row.created_at, row.get_kind_display(),
                         row.quantity_change, row.unit_cost, row.notes)
        )
    return ("Description", "Facility", "Turf", "Start (PKT)", "End (PKT)", "Status", "Recorded turf cost (PKR)"), maintenance, (
        lambda row: (row.description, row.turf.facility.name, row.turf.name, row.start_at, row.end_at,
                     row.get_status_display(), row.cost)
    )


def financial_sections(bookings, payments, expenses):
    """Make the summary, bookings, payments, and expense tables for the report."""
    metrics, rate = financial_metrics(bookings, payments, expenses, statement=True)
    summary = [(label, value, "") for label, value in metrics]
    summary.append(("Collection rate", "", rate))
    return {
        "summary": ("Financial Summary", ("Metric", "Amount (PKR)", "Collection rate (%)"), summary, tuple),
        "bookings": (
            "Booking balances",
            ("Booking", "Customer", "Facility", "Turf", "Start (PKT)", "Booking status", "Booking value (PKR)",
             "Received (PKR)", "Refunded (PKR)", "Net received (PKR)", "Outstanding (PKR)"),
            with_payment_balances(bookings),
            lambda row: (row.pk, row.customer_name, row.turf.facility.name, row.turf.name, row.start_at,
                         row.get_status_display(), row.total_amount, row.received, row.refunded, row.net_received,
                         row.outstanding if row.status in BOOKED_STATUSES else ""),
        ),
        "payments": (
            "Payment transactions",
            ("Payment", "Booking", "Customer", "Facility", "Paid at (PKT)", "Booking status", "Kind", "Method",
             "Received (PKR)", "Refunded (PKR)"),
            payments,
            lambda row: (row.pk, row.booking_id, row.booking.customer_name, row.booking.turf.facility.name, row.paid_at,
                         row.booking.get_status_display(), row.get_kind_display(), row.get_method_display(),
                         row.amount if row.kind == Payment.Kind.RECEIVED else ZERO,
                         row.amount if row.kind == Payment.Kind.REFUNDED else ZERO),
        ),
        "expenses": ("Expense transactions", *expense_export(expenses)),
    }


def expense_export(expenses):
    """Get the column names and values for the expense table."""
    return ("Expense", "Facility", "Date", "Category", "Description", "Amount (PKR)"), expenses, (
        lambda row: (row.pk, row.facility.name, row.expense_date, row.category, row.description, row.amount)
    )


def statement_totals(kind, rows):
    """Make a short list of totals for the chosen report."""
    if kind == "bookings":
        value = rows.filter(status__in=BOOKED_STATUSES).aggregate(total=Sum("total_amount", default=ZERO))["total"]
        return [("Reservations", rows.count()), ("Confirmed and completed booking value (PKR)", value)]
    if kind == "payments":
        totals = payment_totals(rows)
        return [("Gross receipts (PKR)", totals["received"]), ("Refunds (PKR)", totals["refunded"]),
                ("Net collections (PKR)", totals["received"] - totals["refunded"])]
    if kind == "expenses":
        stats = expense_statistics(rows)
        return [("Expense entries", stats["count"]), ("Recorded expenses (PKR)", stats["total"])]
    if kind == "inventory":
        stats, totals = inventory_statistics(rows, include_cost=True)
        return [("Active items", stats["active"]), ("Active units in stock", totals["units"]),
                ("Estimated active stock value (PKR)", totals["stock_value"])]
    if kind == "stock":
        totals = stock_totals(rows)
        return [("Stock movements", totals["total"]), ("Units added", totals["added"]), ("Units removed", -totals["removed"])]
    totals = rows.aggregate(count=Count("pk"), cost=Sum("cost", default=ZERO))
    return [("Maintenance jobs", totals["count"]), ("Recorded turf costs (PKR)", totals["cost"])]


def stock_totals(rows):
    """Count stock changes and add up units added and taken out."""
    return rows.aggregate(total=Count("pk"), added=Sum("quantity_change", filter=Q(quantity_change__gt=0), default=0),
                          removed=Sum("quantity_change", filter=Q(quantity_change__lt=0), default=0))


def report_cell(value):
    """Format a number or date for a report. Leave missing values blank."""
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if isinstance(value, datetime):
        return timezone.localtime(value, LOCAL_ZONE).isoformat(sep=" ", timespec="minutes")
    if isinstance(value, date):
        return value.isoformat()
    return "" if value is None else value


class CSVBuffer:
    """Pass each CSV line on as soon as it is ready."""
    def write(self, value):
        """Give the CSV writer its line of text back."""
        return value


def export_rows(rows, cells):
    """Get the values for one report row at a time."""
    for row in rows.iterator(chunk_size=1000) if hasattr(rows, "iterator") else rows:
        yield cells(row)


def csv_download(kind, sections):
    """Send the report as a CSV file, one line at a time."""
    def records():
        """Make CSV lines and keep spreadsheet apps from running text as a formula."""
        writer = csv.writer(CSVBuffer())
        for index, (title, columns, rows, cells) in enumerate(sections):
            if index:
                yield writer.writerow(())
                yield writer.writerow((title,))
            yield writer.writerow(columns)
            for row in export_rows(rows, cells):
                values = []
                for value in row:
                    cell = report_cell(value)
                    if isinstance(value, str) and (value.lstrip().startswith(("=", "+", "-", "@"))
                                                   or value.startswith(("\t", "\r", "\n"))):
                        cell = "'" + cell
                    values.append(cell)
                yield writer.writerow(values)

    response = StreamingHttpResponse(records(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="turfmate-{kind}.csv"'
    return response


def table(title, columns, rows, cells=tuple):
    """Make a table with a title and format its values."""
    return title, columns, [tuple(map(report_cell, cells(row))) for row in rows]


@role_required(User.Role.OWNER)
@require_safe
@never_cache
def reports(request, section="overview", download=None):
    """Show the owner's reports or let the owner download them as CSV or PDF."""
    if section not in TABS:
        raise Http404
    facilities = owner_facilities(request.user).filter(deleted_at__isnull=True)
    data = request.GET.copy()
    if not data.get("period"):
        data["period"] = "custom" if data.get("start") or data.get("end") else "month"
        if data["period"] == "custom":
            today = timezone.localdate(timezone=LOCAL_ZONE)
            data.setdefault("start", today.replace(day=1).isoformat())
            data.setdefault("end", today.isoformat())
    form = OwnerReportForm(data, facilities=facilities, section=section)
    export_kind = request.GET.get("type", "financial")
    if section == "export" and export_kind not in EXPORTS:
        form.add_error(None, "Choose a valid report type.")
    context = {"title": TABS[section], "kind": "reports", "form": form, "section": section, "tabs": TABS,
               "exports": EXPORTS, "export_kind": export_kind}
    template = "owner/reports.html"
    if not form.is_valid():
        if download:
            return HttpResponseBadRequest("Choose valid report filters before downloading.")
        return render(request, template, context, status=400)

    criteria = form.cleaned_data
    start, end = criteria["start"], criteria["end"]
    form.data["start"] = start.isoformat()
    form.data["end"] = end.isoformat()
    turf, facility = criteria.get("turf"), criteria["facility"]
    if facility or turf:
        facilities = facilities.filter(pk=facility.pk if facility else turf.facility_id)
    scope = Booking.objects.filter(turf__facility__in=facilities)
    if turf:
        scope = scope.filter(turf=turf)
    bookings = in_period(scope, "start_at", start, end).select_related("turf__facility").order_by("-start_at", "-pk")
    if criteria.get("status"):
        bookings = bookings.filter(status=criteria["status"])
    payments = in_period(Payment.objects.filter(booking__in=scope), "paid_at", start, end).select_related(
        "booking__turf__facility",
    ).order_by("-paid_at", "-pk")
    expenses = in_period(Expense.objects.filter(facility__in=facilities), "expense_date", start, end,
                         date_field=True).select_related("facility").order_by("-expense_date", "-pk")
    items = InventoryItem.objects.filter(facility__in=facilities).select_related("facility").order_by("name", "pk")
    stock = in_period(InventoryTransaction.objects.filter(item__in=items), "created_at", start, end).select_related(
        "item__facility",
    ).order_by("-created_at", "-pk")
    maintenance = in_period(MaintenanceRecord.objects.filter(turf__facility__in=facilities), "start_at", start, end
                            ).select_related("turf__facility").order_by("-start_at", "-pk")

    context.update(valid=True, start=start, end=end, turf=turf)
    report_tables, charts = [], []
    if section == "export":
        if export_kind == "financial":
            sections = financial_sections(bookings, payments, expenses)
            detail_key = request.GET.get("detail", "bookings")
            details = {key: value[0] for key, value in sections.items() if key != "summary"}
            if detail_key not in details:
                detail_key = "bookings"
            main_table = sections[detail_key]
            totals = []
        else:
            main_table = (EXPORTS[export_kind], *export_table(export_kind, bookings, payments, expenses,
                                                            items, stock, maintenance))
            sections = {export_kind: main_table}
            totals = [] if download == "csv" else [
                (label, report_cell(value)) for label, value in statement_totals(export_kind, main_table[2])
            ]
        if download == "csv":
            return csv_download(export_kind, sections.values())

        facility_label = ", ".join(filter(None, (facility.name, facility.address, facility.city))) if facility else (
            f"All current facilities ({facilities.count()})"
        )
        generated = timezone.localtime(timezone.now(), LOCAL_ZONE)
        note = EXPORT_NOTES.get(export_kind)
        if download == "pdf":
            metadata = (
                ("Account", request.user.name), ("Facility", facility_label),
                ("Period (PKT)", f"{start:%d %b %Y} to {end:%d %b %Y}"),
                ("Generated (PKT)", f"{generated:%d %b %Y, %H:%M}"),
            )
            pdf_sections = [
                (title, columns, (tuple(map(report_cell, row)) for row in export_rows(rows, cells)))
                for title, columns, rows, cells in sections.values()
            ]
            if facility is None:
                pdf_sections.append(("Facilities covered", ("Facility", "City", "Address"),
                                     facilities.values_list("name", "city", "address").iterator()))
            return statement_pdf(export_kind, EXPORTS[export_kind], metadata, pdf_sections, totals, note)

        if export_kind == "financial":
            report_tables.append(table(*sections["summary"]))
            context.update(details=details, current_detail=detail_key)
        query = urlencode({"type": export_kind, "period": "custom", "start": start, "end": end,
                           "facility": facility.pk if facility else ""})
        context.update(download_url=f"{reverse('owner:reports_download')}?{query}",
                       pdf_url=f"{reverse('owner:reports_pdf')}?{query}", facility_label=facility_label,
                       statement_totals=totals, note=note)
    elif section in ("overview", "financial"):
        booked = bookings.filter(status__in=BOOKED_STATUSES)
        money, rate = financial_metrics(bookings, payments, expenses)
        context.update(money=money, stats=[("Collection rate (%)", rate)], note=(
            "Revenue uses booking start dates, collections use payment dates, and expenses use expense dates. "
            "Outstanding balances include payments from all dates. Cash surplus measures cash flow. "
            "Profit requires additional accounting."
        ))
        periods = list(trend_periods(start, end))
        context["trend_chart"] = line_chart("Financial performance", [
            chart("Booking revenue", trend(booked, "start_at", periods, Sum("total_amount")), "PKR"),
            chart("Net collections", trend(payments, "paid_at", periods, payment_net()), "PKR"),
            chart("Expenses", trend(expenses, "expense_date", periods, Sum("amount"), date_field=True), "PKR"),
        ])
        by_turf = booked.order_by().values("turf_id", "turf__name", "turf__facility__name").annotate(
            total=Sum("total_amount"),
        ).order_by("-total", "turf_id")
        report_tables.append(table("Booking value by turf", ("Turf", "Facility", "Value (PKR)"), by_turf[:10],
                                  lambda row: (row["turf__name"], row["turf__facility__name"], row["total"])))
        if section == "financial":
            categories = expenses.order_by().values("category").annotate(total=Sum("amount")).order_by("-total", "category")
            methods = payments.order_by().values("method").annotate(total=payment_net()).order_by("method")
            labels = dict(Payment.Method.choices)
            charts.append(("Payment and expense breakdown", [
                chart("Expenses by category", [(row["category"], row["total"]) for row in categories[:10]], "PKR"),
                chart("Net payments by method", [(labels[row["method"]], row["total"]) for row in methods], "PKR"),
            ]))
            balances = with_payment_balances(booked).filter(outstanding__gt=0)
            main_table = ("Outstanding payments", (*BOOKING_COLUMNS, "Net received (PKR)", "Outstanding (PKR)"),
                          balances, lambda row: (*booking_row(row), row.net_received, row.outstanding))
        else:
            for kind in ("payments", "expenses"):
                columns, rows, cells = export_table(kind, bookings, payments, expenses, items, stock, maintenance)
                report_tables.append(table(f"Recent {kind}", columns, rows[:5], cells))
            main_table = "Recent bookings", BOOKING_COLUMNS, bookings, booking_row
    elif section == "bookings":
        by_status = breakdown(bookings, "status", Booking.Status.choices)
        total = sum(count for _, count in by_status)
        booked = bookings.filter(status__in=BOOKED_STATUSES)
        duration = F("end_at") - F("start_at")
        totals = booked.aggregate(count=Count("pk"), value=Sum("total_amount", default=ZERO), duration=Sum(duration))
        closed = sum(count for label, count in by_status if label in ("Cancelled", "Rejected"))
        context.update(stats=[("Reservations", total), ("Confirmed and completed", totals["count"]),
                              ("Booked hours", hours(totals["duration"])),
                              ("Cancelled or rejected (%)", Decimal(closed) * 100 / total if total else ZERO)],
                       money=[("Booking value", totals["value"])],
                       note="Reservations use local start dates. Confirmed and completed bookings contribute their full interval and booked value.")
        periods = list(trend_periods(start, end))
        context["trend_chart"] = line_chart("Booking trend", [chart("Reservations", trend(bookings, "start_at", periods))])
        context["status_chart"] = donut_chart("Booking status", by_status)
        charts.append(("Sources and weekdays", [chart("Bookings by source", breakdown(bookings, "source", Booking.Source.choices)),
                                               chart("Bookings by weekday", weekday_counts(bookings, start))]))
        payable = Q(status__in=BOOKED_STATUSES)
        performance = bookings.order_by().values("turf_id", "turf__name", "turf__facility__name").annotate(
            count=Count("pk"), duration=Sum(duration, filter=payable),
            value=Sum("total_amount", filter=payable, default=ZERO),
        ).order_by("-duration", "turf_id")
        report_tables.append(table("Turf activity", ("Turf", "Facility", "Reservations", "Booked hours", "Value (PKR)"),
                                  performance[:10], lambda row: (row["turf__name"], row["turf__facility__name"],
                                                                 row["count"], hours(row["duration"]), row["value"])))
        main_table = "Recent reservations", BOOKING_COLUMNS, bookings, booking_row
    else:
        stats, totals = inventory_statistics(items, include_cost=True)
        jobs = breakdown(maintenance, "status", MaintenanceRecord.Status.choices)
        movement_stats = stock_totals(stock)
        context.update(stats=[("Active items", stats["active"]), ("Low-stock items", stats["low"]),
                              ("Out of stock", stats["out"]), ("Units in stock", totals["units"]),
                              ("Stock movements", movement_stats["total"]), ("Units added", movement_stats["added"]),
                              ("Units removed", -movement_stats["removed"]),
                              ("Maintenance jobs", sum(count for _, count in jobs)), *jobs],
                       money=[("Estimated stock value", totals["stock_value"]),
                              ("Recorded maintenance cost", maintenance.aggregate(total=Sum("cost", default=ZERO))["total"])],
                       note="Inventory values use current reference costs. Maintenance costs come from turf records, while cash expenses come from facility expense entries.")
        periods = list(trend_periods(start, end))
        categories = items.filter(is_active=True).order_by().values("category").annotate(
            value=Sum(F("quantity") * F("cost_per_unit"), default=ZERO, output_field=DecimalField()),
        ).order_by("-value", "category")
        charts.extend([
            ("Inventory performance", [chart("Stock movement trend", trend(stock, "created_at", periods)),
                                       chart("Inventory value by category", [(row["category"] or "Uncategorized", row["value"])
                                                                             for row in categories[:10]], "PKR")]),
            ("Maintenance performance", [chart("Recorded maintenance cost trend",
                                                trend(maintenance, "start_at", periods, Sum("cost")), "PKR")]),
        ])
        used = stock.filter(kind=InventoryTransaction.Kind.USAGE).order_by().values(
            "item_id", "item__name", "item__unit", "item__facility__name",
        ).annotate(units=-Sum("quantity_change")).order_by("-units", "item_id")
        costs = maintenance.order_by().values("turf_id", "turf__name", "turf__facility__name").annotate(
            jobs=Count("pk"), total=Sum("cost"),
        ).order_by("-total", "turf_id")
        report_tables.extend([
            table("Low-stock watchlist", ("Item", "Facility", "Remaining", "Reorder level", "Unit"),
                  items.filter(LOW_STOCK).order_by("quantity", "pk")[:10],
                  lambda row: (row.name, row.facility.name, row.quantity, row.reorder_level, row.unit)),
            table("Most-used inventory items", ("Item", "Facility", "Units used", "Unit"), used[:10],
                  lambda row: (row["item__name"], row["item__facility__name"], row["units"], row["item__unit"])),
            table("Maintenance cost by turf", ("Turf", "Facility", "Jobs", "Cost (PKR)"), costs[:10],
                  lambda row: (row["turf__name"], row["turf__facility__name"], row["jobs"], row["total"])),
        ])
        main_table = "Maintenance history", *export_table("maintenance", bookings, payments, expenses, items, stock, maintenance)

    title, columns, rows, cells = main_table
    page = Paginator(rows, 25).get_page(request.GET.get("page"))
    context.update(tables=report_tables, charts=charts, page=page, main_table=table(title, columns, page, cells))
    return render(request, template, context)


def hours(duration):
    """Turn a length of time into hours, or give zero if it is missing."""
    return Decimal(str(duration.total_seconds())) / 3600 if duration else ZERO
