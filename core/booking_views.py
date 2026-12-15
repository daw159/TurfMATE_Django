from django.core.exceptions import ValidationError
from django.http import JsonResponse

from .services.booking import booking_quote


def booking_quote_response(turf, form):
    """Send the booking price or an error if the booking cannot be made."""
    if not form.is_valid():
        return JsonResponse({"error": "Enter valid start and end dates and times."}, status=400)
    try:
        result = booking_quote(turf, form.cleaned_data["start_at"], form.cleaned_data["end_at"])
    except ValidationError as error:
        return JsonResponse({"error": error.messages[0]}, status=400)
    return JsonResponse(result)
