from django import forms

from core.booking_forms import BookingIntervalForm
from core.services.booking import validate_phone


class CustomerBookingForm(BookingIntervalForm):
    """Ask for booking times and the customer's phone number."""
    customer_phone = forms.CharField(
        label="Contact phone", max_length=30, validators=[validate_phone],
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}),
    )
