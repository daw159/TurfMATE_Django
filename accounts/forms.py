from django import forms
from django.contrib.auth.forms import AuthenticationForm, BaseUserCreationForm, PasswordChangeForm
from django.core.validators import RegexValidator

from .models import User


class EmailLoginForm(AuthenticationForm):
    username = forms.EmailField(
        label="Email",
        max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "username", "autofocus": True}),
    )

    def clean_username(self):
        return User.objects.normalize_email(self.cleaned_data["username"])


class ProfileForm(forms.ModelForm):
    name = forms.CharField(min_length=2, max_length=100, label="Full name")
    phone = forms.CharField(
        required=False, max_length=30,
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}),
        validators=[RegexValidator(r"^[+() .-]*[0-9][0-9+() .-]*$", "Enter a valid phone number.")],
    )

    class Meta:
        model = User
        fields = ("name", "phone")


class RegistrationForm(BaseUserCreationForm, ProfileForm):
    role = forms.ChoiceField(
        choices=[(User.Role.CUSTOMER, "Customer"), (User.Role.OWNER, "Owner")],
    )

    class Meta(ProfileForm.Meta):
        fields = ("name", "email", "phone", "role")
        widgets = {"email": forms.EmailInput(attrs={"autocomplete": "email"})}

    def clean_email(self):
        return User.objects.normalize_email(self.cleaned_data["email"])


class AccountPasswordChangeForm(PasswordChangeForm):
    def save(self, commit=True):
        user = super().save(commit=False)
        user.must_change_password = False
        if commit:
            user.save(update_fields=["password", "must_change_password"])
        return user
