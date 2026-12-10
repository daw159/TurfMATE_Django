from django.urls import path

from accounts.models import User
from core.inventory_views import inventory_patterns
from core.maintenance_views import maintenance_patterns

from . import booking_views, operations_views, report_views, staff_views, views

app_name = "owner"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("reports/", report_views.reports, name="reports"),
    path("reports/download/", report_views.reports, {"section": "export", "download": "csv"}, name="reports_download"),
    path("reports/download/pdf/", report_views.reports, {"section": "export", "download": "pdf"}, name="reports_pdf"),
    path("reports/<slug:section>/", report_views.reports, name="report_section"),
    path("expenses-inventory/", operations_views.overview, name="operations_overview"),
    path("expenses/", operations_views.expenses, name="expenses"),
    path("expenses/new/", operations_views.expense_edit, name="expense_create"),
    path("expenses/<int:pk>/", operations_views.expense_detail, name="expense_detail"),
    path("expenses/<int:pk>/edit/", operations_views.expense_edit, name="expense_edit"),
    path("facilities/", views.catalog, {"kind": "facilities"}, name="facilities"),
    path("facilities/new/", views.edit, {"kind": "facilities"}, name="facilities_create"),
    path("facilities/<int:pk>/edit/", views.edit, {"kind": "facilities"}, name="facilities_edit"),
    path("facilities/<int:pk>/archive/", views.archive, {"kind": "facilities"}, name="facilities_archive"),
    path("turfs/", views.catalog, {"kind": "turfs"}, name="turfs"),
    path("turfs/new/", views.edit, {"kind": "turfs"}, name="turfs_create"),
    path("turfs/<int:pk>/edit/", views.edit, {"kind": "turfs"}, name="turfs_edit"),
    path("turfs/<int:pk>/archive/", views.archive, {"kind": "turfs"}, name="turfs_archive"),
    path("pricing/", views.pricing, name="pricing"),
    path("pricing/<int:pk>/", views.pricing, name="pricing_schedule"),
    path("bookings/", booking_views.bookings, name="bookings"),
    path("bookings/new/", booking_views.manual, name="booking_manual"),
    path("bookings/quote/", booking_views.manual_quote, name="booking_quote"),
    path("bookings/<int:pk>/", booking_views.detail, name="booking_detail"),
    path("bookings/<int:pk>/payment/", booking_views.payment, name="booking_payment"),
    path("bookings/<int:pk>/status/", booking_views.status, name="booking_status"),
    path("staff/", staff_views.team, name="staff"),
    path("staff/new/", staff_views.edit, name="staff_create"),
    path("staff/<int:pk>/", staff_views.detail, name="staff_detail"),
    path("staff/<int:pk>/edit/", staff_views.edit, name="staff_edit"),
    path("staff/<int:pk>/access/", staff_views.access, name="staff_access"),
] + inventory_patterns(User.Role.OWNER) + maintenance_patterns(User.Role.OWNER)
