from datetime import datetime, time, timedelta

from django import forms
from django.db.models import Q

from accounts.models import User
from core.models import MaintenanceRecord
from core.services.pricing import LOCAL_ZONE


class TurfSelect(forms.Select):
    """Make a turf list that knows which facility each turf is in."""
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        """Add the facility ID to the turf choice."""
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        if value:
            option["attrs"]["data-facility"] = value.instance.facility_id
        return option


class TurfChoice(forms.ModelChoiceField):
    """Show both the facility and turf names in each choice."""
    def label_from_instance(self, turf):
        """Make the list label with the facility and turf names."""
        return f"{turf.facility.name} · {turf.name}"


def datetime_input():
    """Make a box for choosing a date and time."""
    return forms.DateTimeInput(format="%Y-%m-%dT%H:%M:%S", attrs={"type": "datetime-local", "step": "1"})


class MaintenanceForm(forms.ModelForm):
    """Ask for the turf, work details, and times for a maintenance job."""
    facility = forms.ModelChoiceField(queryset=None, empty_label="Choose a facility")
    turf = TurfChoice(queryset=None, empty_label="Choose a turf", widget=TurfSelect)
    cost = forms.DecimalField(label="Maintenance cost (PKR)", min_value=0, max_digits=10, decimal_places=2)

    class Meta:
        model = MaintenanceRecord
        fields = ("facility", "turf", "description", "start_at", "end_at", "cost")
        labels = {"start_at": "Starts (PKT)", "end_at": "Ends (PKT)"}
        help_texts = {"end_at": "Leave blank to block availability from the start time until the work is completed."}
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, actor, facilities, turfs, **kwargs):
        """Set up the turf and facility lists. Show the cost box to owners."""
        super().__init__(*args, **kwargs)
        self.fields["facility"].queryset = facilities
        self.fields["turf"].queryset = turfs
        self.fields["start_at"].widget = datetime_input()
        self.fields["end_at"].widget = datetime_input()
        if self.instance.pk:
            self.initial["facility"] = self.instance.turf.facility_id
        if actor.role != User.Role.OWNER:
            del self.fields["cost"]

    def clean(self):
        """Check that the turf is in the chosen facility and that the end time is later."""
        cleaned = super().clean()
        facility, turf = cleaned.get("facility"), cleaned.get("turf")
        if facility and turf and turf.facility_id != facility.pk:
            self.add_error("turf", "Choose a turf in the selected facility.")
        start, end = cleaned.get("start_at"), cleaned.get("end_at")
        if start and end and end <= start:
            self.add_error("end_at", "End must be after start.")
        return cleaned


class CompletionForm(forms.Form):
    """Ask when the maintenance work ended."""
    end_at = forms.DateTimeField(label="End time (PKT)", widget=datetime_input())


class MaintenanceFilter(forms.Form):
    """Let users choose which maintenance jobs to see."""
    q = forms.CharField(
        label="Search", max_length=150, required=False,
        widget=forms.TextInput(attrs={"type": "search", "placeholder": "Description, turf or facility"}),
    )
    facility = forms.ModelChoiceField(queryset=None, empty_label="All Facilities", required=False)
    turf = TurfChoice(queryset=None, empty_label="All turfs", required=False, widget=TurfSelect)
    status = forms.ChoiceField(
        choices=[("", "All statuses"), *MaintenanceRecord.Status.choices], required=False,
    )
    date_from = forms.DateField(label="From date", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(label="To date", required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, *args, facilities, turfs, **kwargs):
        """Fill the facility and turf lists with the allowed choices."""
        super().__init__(*args, **kwargs)
        self.fields["facility"].queryset = facilities
        self.fields["turf"].queryset = turfs

    def clean(self):
        """Check that the last day is on or after the first day."""
        cleaned = super().clean()
        start, end = cleaned.get("date_from"), cleaned.get("date_to")
        if start and end and end < start:
            self.add_error("date_to", "Choose an end date on or after the start date.")
        return cleaned

    def apply(self, records):
        """Keep only jobs that match the choices, search words, and dates."""
        values = self.cleaned_data
        if values.get("facility"):
            records = records.filter(turf__facility=values["facility"])
        if values.get("turf"):
            records = records.filter(turf=values["turf"])
        if values.get("status"):
            records = records.filter(status=values["status"])
        if values.get("q"):
            q = values["q"]
            records = records.filter(
                Q(description__icontains=q) | Q(turf__name__icontains=q) | Q(turf__facility__name__icontains=q)
            )
        if values.get("date_from"):
            start = datetime.combine(values["date_from"], time.min, tzinfo=LOCAL_ZONE)
            records = records.filter(Q(end_at__gt=start) | Q(end_at__isnull=True))
        if values.get("date_to"):
            end = datetime.combine(values["date_to"], time.max, tzinfo=LOCAL_ZONE)
            records = records.filter(start_at__lte=end)
        return records
