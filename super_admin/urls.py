from django.urls import path

from accounts.views import dashboard

from . import views

app_name = "super_admin"
urlpatterns = [
    path("", dashboard, {"role": "super_admin"}, name="dashboard"),
    path("facilities/", views.facilities, name="facilities"),
    path("facilities/<int:pk>/review/", views.review, name="facility_review"),
]
