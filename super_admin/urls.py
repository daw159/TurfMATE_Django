from django.urls import path

from . import views

app_name = "super_admin"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("reports/", views.reports, name="reports"),
    path("facilities/", views.facilities, name="facilities"),
    path("facilities/<int:pk>/review/", views.review, name="facility_review"),
]
