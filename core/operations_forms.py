from django import forms

from core.booking_forms import BookingIntervalForm
from core.models import Booking, Facility, Turf
from core.services.booking import eligible_turfs, validate_phone

class QuoteTurfChoice(forms.ModelChoiceField):
    def label_from_instance(self, turf):
        return f"{turf.facility.name} — {turf.name} (base: PKR {turf.hourly_price:.2f}/hr)"


class BookingQuoteForm(BookingIntervalForm):
    turf = QuoteTurfChoice(queryset=Turf.objects.none(), empty_label="Select a turf")

    def __init__(self, *args, facilities, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["turf"].queryset = eligible_turfs().filter(facility__in=facilities).select_related("facility").order_by(
            "facility__name", "name", "pk",
        )
        self.order_fields(("turf", "customer_name", "customer_phone", "source", "start_at", "end_at", "notes"))


class ManualBookingForm(BookingQuoteForm):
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
    def label_from_instance(self, turf):
        return f"{turf.facility.name} — {turf.name}"


class BookingFilterForm(forms.Form):
    facility = forms.ModelChoiceField(queryset=Facility.objects.none(), required=False, empty_label="All Facilities")
    turf = BookingFilterTurfChoice(queryset=Turf.objects.none(), required=False, empty_label="All Turfs")
    date_from = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    status = forms.ChoiceField(
        choices=[("all", "All"), *Booking.Status.choices], initial="all", required=False, widget=forms.HiddenInput,
    )

    def __init__(self, *args, facilities, **kwargs):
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
        cleaned = super().clean()
        date_from, date_to = cleaned.get("date_from"), cleaned.get("date_to")
        if date_from and date_to and date_to < date_from:
            self.add_error("date_to", "Choose a date on or after the start date.")
        return cleaned
