from django import forms
from django.contrib.auth.forms import AuthenticationForm, BaseUserCreationForm, PasswordChangeForm
from django.contrib.auth.password_validation import (
    MinimumLengthValidator, NumericPasswordValidator, get_default_password_validators,
)
from django.core.validators import RegexValidator

from .models import User


class EmailLoginForm(AuthenticationForm):
    """Ask for the user's email and password to sign in."""
    username = forms.EmailField(
        label="Email address",
        max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "username", "autofocus": True, "placeholder": "you@example.com"}),
    )

    def __init__(self, *args, **kwargs):
        """Add a hint to the password box."""
        super().__init__(*args, **kwargs)
        self.fields["password"].widget.attrs["placeholder"] = "Enter your password"

    def clean_username(self):
        """Put the sign-in email in the standard form."""
        return User.objects.normalize_email(self.cleaned_data["username"])


class ProfileForm(forms.ModelForm):
    """Ask for the user's name and phone number."""
    name = forms.CharField(
        min_length=2, max_length=100, label="Full name",
        widget=forms.TextInput(attrs={"autocomplete": "name", "placeholder": "Enter your full name"}),
    )
    phone = forms.CharField(
        required=False, max_length=30, label="Phone number",
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel", "placeholder": "03XX XXXXXXX"}),
        validators=[RegexValidator(r"^[+() .-]*[0-9][0-9+() .-]*$", "Enter a valid phone number.")],
    )

    class Meta:
        model = User
        fields = ("name", "phone")


class PasswordGuidance:
    """Give forms help text about password rules."""
    @property
    def password_requirements(self):
        """Get the password rules and tell the page which ones it can check."""
        requirements = []
        for validator in get_default_password_validators():
            if type(validator) is MinimumLengthValidator:
                check, minimum = "length", validator.min_length
            elif type(validator) is NumericPasswordValidator:
                check, minimum = "numeric", None
            else:
                check, minimum = "server", None
            requirements.append((validator.get_help_text(), check, minimum))
        return requirements


class RegistrationForm(PasswordGuidance, BaseUserCreationForm, ProfileForm):
    """Ask for the details needed to make a customer or owner account."""
    role = forms.ChoiceField(
        choices=[(User.Role.CUSTOMER, "Customer"), (User.Role.OWNER, "Arena Owner")],
        widget=forms.RadioSelect, initial=User.Role.CUSTOMER,
    )

    class Meta(ProfileForm.Meta):
        fields = ("name", "email", "phone", "role")
        labels = {"email": "Email address"}
        widgets = {"email": forms.EmailInput(attrs={"autocomplete": "email", "placeholder": "you@example.com"})}

    def __init__(self, *args, **kwargs):
        """Add hints to help users enter their new password twice."""
        super().__init__(*args, **kwargs)
        self.fields["password1"].widget.attrs["placeholder"] = "Choose a password"
        self.fields["password2"].label = "Confirm password"
        self.fields["password2"].widget.attrs["placeholder"] = "Re-enter your password"

    def clean_email(self):
        """Put the new user's email in the standard form."""
        return User.objects.normalize_email(self.cleaned_data["email"])


class AccountPasswordChangeForm(PasswordGuidance, PasswordChangeForm):
    """Ask for the old password and the new password."""
    def __init__(self, *args, **kwargs):
        """Add labels and hints to the password boxes."""
        super().__init__(*args, **kwargs)
        self.fields["old_password"].widget.attrs["placeholder"] = "Enter your current password"
        self.fields["new_password1"].widget.attrs["placeholder"] = "Choose a new password"
        self.fields["new_password2"].label = "Confirm new password"
        self.fields["new_password2"].widget.attrs["placeholder"] = "Re-enter your new password"

    def save(self, commit=True):
        """Set the new password and clear the need to change it."""
        user = super().save(commit=False)
        user.must_change_password = False
        if commit:
            user.save(update_fields=["password", "must_change_password"])
        return user
