from django.urls import path

from accounts.views import dashboard

app_name = "super_admin"
urlpatterns = [path("", dashboard, {"role": "super_admin"}, name="dashboard")]
