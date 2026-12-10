from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

app_name = "accounts"
urlpatterns = [
    path("login/", views.AccountLoginView.as_view(), name="login"),
    path("register/", views.register, name="register"),
    path("logout/", LogoutView.as_view(next_page="core:home", redirect_field_name=None), name="logout"),
    path("profile/", views.profile, name="profile"),
    path("password/change/", views.AccountPasswordChangeView.as_view(), name="password_change"),
]
