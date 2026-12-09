from django import forms

from datetime import time

from core.models import Facility, PricingRule, Turf


DAYS = tuple(enumerate(("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")))
DEFAULT_WEEKEND = (4, 5, 6)
SUGGESTED_SLOTS = [
    {"name": "Morning", "start_time": time(6), "end_time": time(12)},
    {"name": "Afternoon", "start_time": time(12), "end_time": time(18)},
    {"name": "Evening / Maghrib", "start_time": time(18), "end_time": time(20)},
    {"name": "Night Peak", "start_time": time(20), "end_time": time(23)},
    {"name": "Late Night", "start_time": time(23), "end_time": time(3)},
    {"name": "Before Sunrise", "start_time": time(3), "end_time": time(6)},
]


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


class PricingRuleForm(forms.ModelForm):
    hourly_price = forms.DecimalField(label="PKR per hour", min_value=0, max_digits=10, decimal_places=2)
    weekday = forms.TypedChoiceField(
        choices=[("", "Every day"), *DAYS],
        coerce=int, empty_value=None, required=False, label="Start day",
    )

    class Meta:
        model = PricingRule
        fields = ("name", "weekday", "start_time", "end_time", "hourly_price",
                  "valid_from", "valid_to", "is_active")
        labels = {"is_active": "Active"}
        widgets = {
            "start_time": forms.TimeInput(format="%H:%M:%S", attrs={"type": "time", "step": "1"}),
            "end_time": forms.TimeInput(format="%H:%M:%S", attrs={"type": "time", "step": "1"}),
            "valid_from": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "valid_to": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
        }

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start_time"), cleaned.get("end_time")
        valid_from, valid_to = cleaned.get("valid_from"), cleaned.get("valid_to")
        if start is not None and start == end:
            self.add_error("end_time", "Start and end times must differ.")
        if valid_from is not None and valid_to is not None and valid_to < valid_from:
            self.add_error("valid_to", "Valid through must be on or after Valid from.")
        return cleaned


PricingScheduleFormSet = forms.formset_factory(PricingRuleForm, can_delete=True)


class PricingTurfChoice(forms.ModelChoiceField):
    def label_from_instance(self, turf):
        return f"{turf.facility.name} — {turf.name} (base: PKR {turf.hourly_price:.2f}/hr)"


class PricingTurfForm(forms.Form):
    turf = PricingTurfChoice(queryset=Turf.objects.none(), empty_label=None)


class PricingWeekendForm(forms.Form):
    weekend_days = forms.TypedMultipleChoiceField(
        label="Weekend days", choices=DAYS, coerce=int, required=False,
        widget=forms.CheckboxSelectMultiple,
    )


class PricingSlotForm(forms.Form):
    name = forms.CharField(label="Time slot name", max_length=100)
    start_time = forms.TimeField(
        label="Start time", widget=forms.TimeInput(format="%H:%M:%S", attrs={"type": "time", "step": "1"}),
    )
    end_time = forms.TimeField(
        label="End time", widget=forms.TimeInput(format="%H:%M:%S", attrs={"type": "time", "step": "1"}),
    )
    weekday_price = forms.DecimalField(label="Weekday price (PKR/hr)", min_value=0, max_digits=10, decimal_places=2)
    weekend_price = forms.DecimalField(label="Weekend price (PKR/hr)", min_value=0, max_digits=10, decimal_places=2)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("start_time") is not None and cleaned["start_time"] == cleaned.get("end_time"):
            self.add_error("end_time", "Start and end times must differ.")
        return cleaned


PricingSlotFormSet = forms.formset_factory(PricingSlotForm, extra=0, can_delete=True, max_num=20, validate_max=True)


class PricingPreviewForm(forms.Form):
    start_at = forms.DateTimeField(label="Start date and time", widget=forms.DateTimeInput(attrs={"type": "datetime-local"}))
    end_at = forms.DateTimeField(label="End date and time", widget=forms.DateTimeInput(attrs={"type": "datetime-local"}))
