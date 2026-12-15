from django import forms

from core.booking_forms import BookingIntervalForm
from core.models import Booking, Facility, Turf
from core.services.booking import eligible_turfs, validate_phone

class QuoteTurfChoice(forms.ModelChoiceField):
    """Show the facility, turf, and starting price per hour in the list."""
    def label_from_instance(self, turf):
        """Make the list label with the facility, turf, and starting price."""
        return f"{turf.facility.name} — {turf.name} (base: PKR {turf.hourly_price:.2f}/hr)"


class BookingQuoteForm(BookingIntervalForm):
    """Ask for a turf and booking times to check the price."""
    turf = QuoteTurfChoice(queryset=Turf.objects.none(), empty_label="Select a turf")

    def __init__(self, *args, facilities, **kwargs):
        """Set the list of turfs the user can book and put the fields in order."""
        super().__init__(*args, **kwargs)
        self.fields["turf"].queryset = eligible_turfs().filter(facility__in=facilities).select_related("facility").order_by(
            "facility__name", "name", "pk",
        )
        self.order_fields(("turf", "customer_name", "customer_phone", "source", "start_at", "end_at", "notes"))


class ManualBookingForm(BookingQuoteForm):
    """Ask for customer and booking details when staff or an owner makes a booking."""
    customer_name = forms.CharField(label="Customer name", max_length=150)
    customer_phone = forms.CharField(
        label="Contact phone", max_length=30, validators=[validate_phone],
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}),
    )
    source = forms.ChoiceField(
        choices=[(source, source.label) for source in Booking.Source if source != Booking.Source.ONLINE],
        initial=Booking.Source.WALK_IN,
    )
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))


class BookingFilterTurfChoice(forms.ModelChoiceField):
    """Show the turf and facility names in the booking filter."""
    def label_from_instance(self, turf):
        """Make the list label with the facility and turf names."""
        return f"{turf.facility.name} — {turf.name}"


class BookingFilterForm(forms.Form):
    """Let users find bookings by facility, turf, dates, or status."""
    facility = forms.ModelChoiceField(queryset=Facility.objects.none(), required=False, empty_label="All Facilities")
    turf = BookingFilterTurfChoice(queryset=Turf.objects.none(), required=False, empty_label="All Turfs")
    date_from = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    status = forms.ChoiceField(
        choices=[("all", "All"), *Booking.Status.choices], initial="all", required=False, widget=forms.HiddenInput,
    )

    def __init__(self, *args, facilities, **kwargs):
        """Fill the facility list and show turfs that match the selected facility."""
        super().__init__(*args, **kwargs)
        facility_field = self.fields["facility"]
        facility_field.queryset = facilities.order_by("name", "pk")
        self.scoped_turfs = Turf.objects.filter(facility__in=facilities).select_related("facility").order_by(
            "facility__name", "name", "pk",
        )
        try:
            facility = facility_field.to_python(self["facility"].value())
        except forms.ValidationError:
            turfs = self.scoped_turfs.none()
        else:
            turfs = self.scoped_turfs.filter(facility=facility) if facility else self.scoped_turfs
        self.fields["turf"].queryset = turfs

    def clean(self):
        """Check that the last day is on or after the first day."""
        cleaned = super().clean()
        date_from, date_to = cleaned.get("date_from"), cleaned.get("date_to")
        if date_from and date_to and date_to < date_from:
            self.add_error("date_to", "Choose a date on or after the start date.")
        return cleaned
