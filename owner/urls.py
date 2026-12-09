from django.urls import path

from accounts.views import dashboard

app_name = "owner"
urlpatterns = [path("", dashboard, {"role": "owner"}, name="dashboard")]
