from django import forms

from accounts.models import User
from core.models import InventoryItem
from core.services.inventory import ITEM_FIELDS, MAX_MOVEMENT, Kind


class ItemForm(forms.ModelForm):
    """Ask for the details of a new or existing stock item."""
    class Meta:
        model = InventoryItem
        fields = ("facility", *ITEM_FIELDS, "cost_per_unit")
        labels = {"name": "Item name", "cost_per_unit": "Reference unit cost (PKR)"}
        help_texts = {"reorder_level": "The low-stock count includes active items at or below this level."}
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "e.g. Training cones"}),
            "category": forms.TextInput(attrs={"placeholder": "e.g. Sports equipment"}),
            "unit": forms.TextInput(attrs={"placeholder": "e.g. pieces"}),
        }

    def __init__(self, *args, actor, facilities, **kwargs):
        """Let users pick a facility for new items. Show the cost box to owners."""
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            del self.fields["facility"]
        else:
            self.fields["facility"].queryset = facilities
            self.fields["facility"].empty_label = "Choose a facility"
        if actor.role != User.Role.OWNER:
            del self.fields["cost_per_unit"]


class MovementForm(forms.Form):
    """Ask how much stock was added, used, or taken out."""
    operation = forms.ChoiceField(label="Movement type", choices=[
        ("add", "Adjustment in (+)"),
        ("usage", "Usage (−)"),
        ("remove", "Adjustment out (−)"),
    ])
    quantity = forms.IntegerField(min_value=1, max_value=MAX_MOVEMENT)
    unit_cost = forms.DecimalField(
        label="Purchase unit cost (PKR)", required=False, min_value=0,
        max_digits=10, decimal_places=2, help_text="Required for purchases only.",
    )
    notes = forms.CharField(
        required=False, max_length=255, widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Reason or reference"}),
    )

    def __init__(self, *args, actor, **kwargs):
        """Give owners the choice to record a purchase and its cost."""
        super().__init__(*args, **kwargs)
        if actor.role == User.Role.OWNER:
            self.fields["operation"].choices = [(Kind.PURCHASE, "Purchase (+)"), *self.fields["operation"].choices]
        else:
            del self.fields["unit_cost"]

    def clean(self):
        """Check that a cost is given for a purchase and only for a purchase."""
        cleaned = super().clean()
        operation = cleaned.get("operation")
        if operation == Kind.PURCHASE and "unit_cost" in cleaned and cleaned["unit_cost"] is None:
            self.add_error("unit_cost", "Enter the actual unit cost for this purchase.")
        elif operation and operation != Kind.PURCHASE and cleaned.get("unit_cost") is not None:
            self.add_error("unit_cost", "Choose Purchase to record a unit cost.")
        return cleaned

    def movement(self):
        """Get the stock change from the form. Use a minus sign when stock goes down."""
        operation = self.cleaned_data["operation"]
        quantity = self.cleaned_data["quantity"]
        return {
            "kind": operation if operation in (Kind.PURCHASE, Kind.USAGE) else Kind.ADJUSTMENT,
            "quantity_change": -quantity if operation in (Kind.USAGE, "remove") else quantity,
            "unit_cost": self.cleaned_data.get("unit_cost"),
            "notes": self.cleaned_data["notes"],
        }


class InventoryFilter(forms.Form):
    """Let users search for stock items by name, facility, type, or status."""
    q = forms.CharField(
        label="Search", required=False, max_length=150,
        widget=forms.TextInput(attrs={"type": "search", "placeholder": "Item, category or facility"}),
    )
    facility = forms.ModelChoiceField(queryset=None, empty_label="All Facilities", required=False)
    category = forms.ChoiceField(required=False)
    stock = forms.ChoiceField(label="Stock status", required=False, choices=[
        ("", "All statuses"), ("in", "In stock"), ("low", "Low stock"),
        ("out", "Out of stock"), ("inactive", "Inactive"),
    ])
    activity = forms.ChoiceField(label="Item status", required=False, choices=[
        ("", "All items"), ("active", "Active"), ("inactive", "Inactive"),
    ])

    def __init__(self, *args, facilities, categories, **kwargs):
        """Fill the facility and item type lists."""
        super().__init__(*args, **kwargs)
        self.fields["facility"].queryset = facilities
        self.fields["category"].choices = [("", "All categories"), *((name, name) for name in categories)]
