from django.urls import path

from django.views.generic import RedirectView

from . import views

app_name = "customer"
urlpatterns = [
    path("", RedirectView.as_view(pattern_name="core:home"), name="dashboard"),
    path("turfs/", views.browse, name="turfs"),
    path("turfs/<int:pk>/", views.turf_detail, name="turf_detail"),
    path("facilities/", views.facilities, name="facilities"),
    path("facilities/<int:pk>/", views.facility_detail, name="facility_detail"),
]
