from django.urls import path

from accounts.models import User
from core.inventory_views import inventory_patterns
from core.maintenance_views import maintenance_patterns

from . import views

app_name = "staff"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("facilities/", views.facilities, name="facilities"),
    path("bookings/", views.bookings, name="bookings"),
    path("bookings/new/", views.manual, name="booking_manual"),
    path("bookings/quote/", views.manual_quote, name="booking_quote"),
    path("bookings/availability/<int:pk>/", views.availability, name="booking_availability"),
    path("bookings/<int:pk>/", views.detail, name="booking_detail"),
    path("bookings/<int:pk>/status/", views.status, name="booking_status"),
] + inventory_patterns(User.Role.STAFF) + maintenance_patterns(User.Role.STAFF)
