from django.urls import path

from django.views.generic import RedirectView

from . import views

app_name = "customer"
urlpatterns = [
    path("", RedirectView.as_view(pattern_name="core:home"), name="dashboard"),
    path("turfs/", views.browse, name="turfs"),
    path("turfs/<int:pk>/", views.turf_detail, name="turf_detail"),
    path("turfs/<int:pk>/availability/", views.turf_availability, name="turf_availability"),
    path("turfs/<int:pk>/quote/", views.turf_quote, name="turf_quote"),
    path("turfs/<int:pk>/book/", views.book, name="book"),
    path("bookings/", views.bookings, name="bookings"),
    path("bookings/<int:pk>/", views.booking_detail, name="booking_detail"),
    path("facilities/", views.facilities, name="facilities"),
    path("facilities/<int:pk>/", views.facility_detail, name="facility_detail"),
]
