from django import forms

from core.models import Facility, Turf


class FacilityForm(forms.ModelForm):
    class Meta:
        model = Facility
        fields = ("name", "description", "address", "city", "phone", "is_active")
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}


class TurfForm(forms.ModelForm):
    class Meta:
        model = Turf
        fields = ("facility", "name", "sport", "hourly_price", "capacity", "status")

    def __init__(self, *args, facilities, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["facility"].queryset = facilities.order_by("name")
        if self.instance.pk:
            # The facility remains attached to this turf's historical records.
            self.fields["facility"].disabled = True
