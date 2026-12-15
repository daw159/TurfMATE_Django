from decimal import Decimal

from django import forms
from django.utils import timezone

from core.models import Expense, Facility, Payment
from core.operations_forms import ManualBookingForm


CENT = Decimal("0.01")
EXPENSE_CATEGORIES = (
    "Utilities", "Salaries", "Maintenance", "Equipment", "Cleaning",
    "Rent", "Marketing", "Supplies", "Other",
)


class FinanceFilter(forms.Form):
    """Let the owner choose a facility and dates for money records."""
    facility = forms.ModelChoiceField(queryset=Facility.objects.none(), required=False, empty_label="All Facilities")
    date_from = forms.DateField(label="From date", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(label="To date", required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, *args, facilities, **kwargs):
        """Fill the facility list with the allowed choices."""
        super().__init__(*args, **kwargs)
        self.fields["facility"].queryset = facilities

    def clean(self):
        """Check that the last day is on or after the first day."""
        values = super().clean()
        start, end = values.get("date_from"), values.get("date_to")
        if start and end and end < start:
            self.add_error("date_to", "Choose a date on or after the start date.")
        return values


class ExpenseFilter(FinanceFilter):
    """Let the owner search costs by words, facility, type, and dates."""
    q = forms.CharField(
        label="Search", max_length=150, required=False,
        widget=forms.TextInput(attrs={"type": "search", "placeholder": "Description, category or facility"}),
    )
    category = forms.ChoiceField(required=False)

    def __init__(self, *args, categories, **kwargs):
        """Fill the list of cost types and put the fields in order."""
        super().__init__(*args, **kwargs)
        self.fields["category"].choices = [("", "All categories"), *((name, name) for name in categories)]
        self.order_fields(("q", "facility", "category", "date_from", "date_to"))


class ExpenseForm(forms.ModelForm):
    """Ask what the owner spent money on, how much, where, and when."""
    amount = forms.DecimalField(label="Amount (PKR)", max_digits=10, decimal_places=2, min_value=CENT)
    submission = forms.CharField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = Expense
        fields = ("facility", "category", "amount", "expense_date", "description")
        labels = {"description": "Description or reference"}
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
            "expense_date": forms.DateInput(attrs={"type": "date"}),
            "category": forms.TextInput(attrs={"list": "expense-categories"}),
        }

    def __init__(self, *args, facilities, **kwargs):
        """Fill the facility list and start new expenses with today's date."""
        super().__init__(*args, **kwargs)
        self.fields["facility"].queryset = facilities
        if not self.instance.pk:
            self.initial["expense_date"] = timezone.localdate()


class PaymentForm(forms.Form):
    """Ask how much was paid, how it was paid, and for any notes."""
    amount = forms.DecimalField(label="Amount (PKR)", max_digits=10, decimal_places=2, min_value=CENT)
    method = forms.ChoiceField(label="Payment method", choices=Payment.Method.choices)
    notes = forms.CharField(label="Reference or notes", max_length=255, required=False,
                            widget=forms.Textarea(attrs={"rows": 2}))
    submission = forms.CharField(required=False, widget=forms.HiddenInput)


class OwnerManualBookingForm(ManualBookingForm):
    """Ask for booking details and any money the customer paid up front."""
    advance = forms.DecimalField(label="Advance received (PKR)", max_digits=10, decimal_places=2,
                                 min_value=0, required=False)
    payment_method = forms.ChoiceField(choices=Payment.Method.choices, required=False, initial=Payment.Method.CASH)
    payment_notes = forms.CharField(label="Payment reference", max_length=255, required=False)
    submission = forms.CharField(required=False, widget=forms.HiddenInput)

    def clean(self):
        """Check how the customer paid if they paid any money up front."""
        values = super().clean()
        if values.get("advance") and not values.get("payment_method"):
            self.add_error("payment_method", "Choose the method used for the advance.")
        return values
