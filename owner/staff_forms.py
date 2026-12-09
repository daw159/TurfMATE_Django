from django import forms
from django.contrib.auth.forms import BaseUserCreationForm

from accounts.forms import PasswordGuidance, ProfileForm
from accounts.models import User
from core.models import Facility
from core.services.staff import assignable_facilities


class StaffFilterForm(forms.Form):
    q = forms.CharField(label="Search staff", required=False, max_length=100,
                        widget=forms.TextInput(attrs={"placeholder": "Name, email or phone"}))
    facility = forms.ModelChoiceField(required=False, queryset=Facility.objects.none(), empty_label="All Facilities")
    status = forms.ChoiceField(choices=(("all", "All Staff"), ("active", "Active"), ("inactive", "Inactive")),
                               initial="all", required=False, widget=forms.HiddenInput)

    def __init__(self, *args, owner, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["facility"].queryset = Facility.objects.filter(owner=owner).order_by("name", "pk")


class StaffEditForm(ProfileForm):
    facilities = forms.ModelMultipleChoiceField(
        queryset=Facility.objects.none(), required=False, widget=forms.CheckboxSelectMultiple,
    )

    class Meta(ProfileForm.Meta):
        fields = ("name", "email", "phone")
        labels = {"email": "Email address"}
        widgets = {"email": forms.EmailInput(attrs={"autocomplete": "email", "placeholder": "staff@example.com"})}

    def __init__(self, *args, owner, shared=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["facilities"].queryset = assignable_facilities(owner).order_by("name", "pk")
        if shared:
            for name in ("name", "email", "phone"):
                self.fields[name].disabled = True

    def clean_email(self):
        return User.objects.normalize_email(self.cleaned_data["email"])


class StaffCreateForm(PasswordGuidance, BaseUserCreationForm, StaffEditForm):
    class Meta(StaffEditForm.Meta):
        pass

    def __init__(self, *args, **kwargs):
        super().__init__(*args, instance=User(role=User.Role.STAFF, must_change_password=True), **kwargs)
        self.fields["facilities"].required = True
        self.fields["password1"].label = "Temporary password"
        self.fields["password1"].widget.attrs["placeholder"] = "Set a temporary password"
        self.fields["password2"].label = "Confirm temporary password"
        self.fields["password2"].widget.attrs["placeholder"] = "Re-enter the temporary password"
