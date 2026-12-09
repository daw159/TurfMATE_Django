from django.urls import path

from . import booking_views, views

app_name = "owner"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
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
    path("bookings/<int:pk>/status/", booking_views.status, name="booking_status"),
]
