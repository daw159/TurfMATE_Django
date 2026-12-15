from datetime import date, timedelta

from django import forms
from django.utils import timezone

from core.models import Booking, Facility, Turf
from core.services.pricing import LOCAL_ZONE


class ReportDatesForm(forms.Form):
    """Ask for the first and last days of a report."""
    start = forms.DateField(label="From", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    end = forms.DateField(label="To", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    max_days = 367

    def default_dates(self, today):
        """Use today and the 29 days before it when dates are left blank."""
        return today - timedelta(days=29), today

    def clean(self):
        """Fill in missing dates and check that the date range is allowed."""
        data = super().clean()
        today = timezone.localdate(timezone=LOCAL_ZONE)
        default_start, default_end = self.default_dates(today)
        start = data.get("start") or default_start
        end = data.get("end") or default_end
        if start.year < 1001 or end.year >= date.max.year:
            raise forms.ValidationError("Choose dates between the years 1001 and 9998.")
        if start > end:
            raise forms.ValidationError("The start date must be on or before the end date.")
        if (end - start).days + 1 > self.max_days:
            raise forms.ValidationError(f"Choose a date range of {self.max_days} days or fewer.")
        data.update(start=start, end=end)
        return data


class TurfChoiceField(forms.ModelChoiceField):
    """Show both the turf and facility names in each choice."""
    def label_from_instance(self, turf):
        """Make the list label with the turf and facility names."""
        return f"{turf.name} · {turf.facility.name}"


class TurfSelect(forms.Select):
    """Make a turf list that knows which facility each turf is in."""
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        """Add the facility ID to the turf choice."""
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        if value:
            option["attrs"]["data-facility"] = value.instance.facility_id
        return option


class OwnerReportForm(ReportDatesForm):
    """Let the owner choose dates and other filters for a report."""
    facility = forms.ModelChoiceField(Facility.objects.none(), required=False, empty_label="All facilities")
    turf = TurfChoiceField(Turf.objects.none(), required=False, empty_label="All turfs", widget=TurfSelect)
    status = forms.ChoiceField(choices=[("", "All statuses"), *Booking.Status.choices], required=False)
    period = forms.ChoiceField(choices=[
        ("month", "This month"), ("today", "Today"), ("yesterday", "Yesterday"),
        ("week", "This week"), ("year", "This year"), ("custom", "Custom range"),
    ], required=False)
    max_days = 1096
    field_order = ("facility", "turf", "status", "period", "start", "end")

    def __init__(self, *args, facilities, section, **kwargs):
        """Show the choices that fit the report and the owner's facilities."""
        super().__init__(*args, **kwargs)
        self.fields["facility"].queryset = facilities
        if section in ("bookings", "financial"):
            self.fields["turf"].queryset = Turf.objects.filter(facility__in=facilities).select_related(
                "facility",
            ).order_by("facility__name", "name", "pk")
        else:
            del self.fields["turf"]
        if section != "bookings":
            del self.fields["status"]

    def default_dates(self, today):
        """Get the first and last days for the time period the owner picked."""
        period = self.cleaned_data.get("period")
        if period == "today":
            return today, today
        if period == "yesterday":
            yesterday = today - timedelta(days=1)
            return yesterday, yesterday
        if period == "week":
            return today - timedelta(days=today.weekday()), today
        if period == "year":
            return today.replace(month=1, day=1), today
        return today.replace(day=1), today

    def clean(self):
        """Check the report dates and make sure the turf is in the chosen facility."""
        preset = self.cleaned_data.get("period")
        if preset and preset != "custom":
            self.cleaned_data.pop("start", None)
            self.cleaned_data.pop("end", None)
        data = super().clean()
        if preset == "custom":
            for field in ("start", "end"):
                if not self.data.get(field) and field not in self.errors:
                    self.add_error(field, "Enter a date for the custom range.")
        facility, turf = data.get("facility"), data.get("turf")
        if facility and turf and turf.facility_id != facility.pk:
            self.add_error("turf", "Choose a turf at the selected facility.")
        return data
