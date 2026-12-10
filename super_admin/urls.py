from django.urls import path

from . import management, views

app_name = "super_admin"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("reports/", views.reports, name="reports"),
    path("facilities/", views.facilities, name="facilities"),
    path("facilities/<int:pk>/review/", views.review, name="facility_review"),
    path("owners/", management.accounts, {"owners_only": True}, name="owners"),
    path("owners/<int:pk>/status/", management.account_status, {"owners_only": True}, name="owner_status"),
    path("users/", management.accounts, name="users"),
    path("users/<int:pk>/status/", management.account_status, name="user_status"),
]
