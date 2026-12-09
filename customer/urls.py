from django.urls import path

from accounts.views import dashboard

app_name = "customer"
urlpatterns = [path("", dashboard, {"role": "customer"}, name="dashboard")]
