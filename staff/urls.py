from django.urls import path

from accounts.views import dashboard

app_name = "staff"
urlpatterns = [path("", dashboard, {"role": "staff"}, name="dashboard")]
