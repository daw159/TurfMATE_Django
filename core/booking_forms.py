from django import forms


class BookingIntervalForm(forms.Form):
    start_at = forms.DateTimeField(
        label="Starts (PKT)", widget=forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
    )
    end_at = forms.DateTimeField(
        label="Ends (PKT)", widget=forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
    )
