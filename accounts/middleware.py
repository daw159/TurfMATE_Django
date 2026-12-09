from time import time

from django.contrib.auth import SESSION_KEY, logout
from django.shortcuts import redirect
from django.urls import reverse


class AccountSessionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if SESSION_KEY in request.session:
            now = int(time())
            last_activity = request.session.get("last_activity", now)
            if now - last_activity >= 30 * 60 or not request.user.is_authenticated:
                logout(request)
            else:
                request.session["last_activity"] = now
                password_url = reverse("accounts:password_change")
                if request.user.must_change_password and request.path_info not in (
                    password_url, reverse("accounts:logout"),
                ):
                    return redirect("accounts:password_change")
        response = self.get_response(request)
        if request.user.is_authenticated and "last_activity" not in request.session:
            request.session["last_activity"] = int(time())
        return response
