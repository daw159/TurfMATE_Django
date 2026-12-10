from time import time

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from .forms import AccountPasswordChangeForm, EmailLoginForm, ProfileForm, RegistrationForm
from .models import User


def account_layout(user):
    return "workspace.html" if user.role != User.Role.CUSTOMER else None


def signed_in_destination(user):
    if user.must_change_password:
        return "accounts:password_change"
    if user.role == User.Role.CUSTOMER:
        return "core:home"
    return f"{user.role}:dashboard"


class AccountLoginView(LoginView):
    authentication_form = EmailLoginForm
    template_name = "accounts/form.html"
    extra_context = {"title": "Sign in", "action": "Sign in"}
    redirect_authenticated_user = True

    def get_success_url(self):
        return reverse(signed_in_destination(self.request.user))

    def post(self, request, *args, **kwargs):
        window = 300
        timestamp = int(time())
        address = request.META.get("REMOTE_ADDR", "unknown")
        key = f"accounts:login:{address}:{timestamp // window}"
        cache.add(key, 0, timeout=2 * window)
        if cache.incr(key) > 10:
            response = self.render_to_response(
                self.get_context_data(form=self.get_form_class()(), response_throttled=True),
                status=429,
            )
            response["Retry-After"] = str(window - timestamp % window)
            return response
        return super().post(request, *args, **kwargs)


@require_http_methods(["GET", "POST"])
@never_cache
def register(request):
    if request.user.is_authenticated:
        return redirect(signed_in_destination(request.user))
    form = RegistrationForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                form.save()
        except IntegrityError:
            if not User.objects.filter(email=form.cleaned_data["email"]).exists():
                raise
            form.add_error("email", "An account with this email already exists.")
        else:
            messages.success(request, "Account created. Sign in to continue.")
            return redirect("accounts:login")
    return render(request, "accounts/form.html", {
        "form": form, "title": "Create account", "action": "Create account",
    })


@require_http_methods(["GET", "POST"])
@login_required
@never_cache
def profile(request):
    form = ProfileForm(request.POST if request.method == "POST" else None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        user.save(update_fields=["name", "phone"])
        messages.success(request, "Profile updated.")
        return redirect("accounts:profile")
    return render(request, "accounts/profile.html", {
        "form": form, "title": "Your profile", "action": "Save profile",
        "layout": account_layout(request.user),
    })


class AccountPasswordChangeView(PasswordChangeView):
    form_class = AccountPasswordChangeForm
    template_name = "accounts/form.html"
    extra_context = {"title": "Change password", "action": "Change password"}
    success_url = reverse_lazy("accounts:profile")

    def get_context_data(self, **kwargs):
        return super().get_context_data(layout=account_layout(self.request.user), **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Password changed.")
        return response


@require_safe
@login_required
@never_cache
def dashboard(request, role):
    if request.user.role != role:
        return HttpResponseForbidden("You do not have access to this portal.")
    return render(request, "accounts/dashboard.html", {
        "layout": account_layout(request.user), "title": f"{request.user.get_role_display()} dashboard",
    })
