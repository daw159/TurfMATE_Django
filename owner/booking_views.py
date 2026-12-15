from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from accounts.models import User
from core import operations_views
from core.permissions import role_required
from core.services import finance

from .finance_forms import OwnerManualBookingForm, PaymentForm
from .finance_submissions import submission_token, submit_once


owner_required = role_required(User.Role.OWNER)
bookings = owner_required(operations_views.bookings)
status = owner_required(operations_views.status)
manual_quote = owner_required(operations_views.manual_quote)


@owner_required
def manual(request):
    """Let the owner make a booking and record money paid up front."""
    return operations_views.manual(request, form_class=OwnerManualBookingForm, create_with_advance=_save_advance,
                                   initial={"submission": submission_token(request.user, "booking:advance")})


def _save_advance(*, actor, submission, **values):
    """Save the booking and its first payment only once."""
    return submit_once(
        actor=actor, action="booking:advance", token=submission,
        save=lambda: finance.create_booking_with_advance(actor=actor, **values),
    )


def _booking(request, pk):
    """Find the owner's booking and how much is left to pay."""
    owned = operations_views.scoped_bookings(finance.owner_facilities(request.user))
    return get_object_or_404(finance.with_payment_balances(owned), pk=pk)


def _detail(request, booking, payment_form):
    """Show the booking, past payments, and the form for a new payment."""
    payments = booking.payment_set.select_related("recorded_by").order_by("-paid_at", "-pk")
    return operations_views.render_detail(
        request, booking, payment_form=payment_form, payments=Paginator(payments, 25).get_page(request.GET.get("page")),
        can_receive=booking.status not in finance.CLOSED_STATUSES and booking.outstanding > finance.ZERO,
    )


@owner_required
@require_safe
@never_cache
def detail(request, pk):
    """Open a booking and get the payment form ready."""
    form = PaymentForm(initial={"submission": submission_token(request.user, f"booking:{pk}:payment")})
    return _detail(request, _booking(request, pk), form)


@owner_required
@require_POST
@never_cache
def payment(request, pk):
    """Check the form and record a payment for the booking."""
    booking = _booking(request, pk)
    form = PaymentForm(request.POST)
    if form.is_valid():
        values = form.cleaned_data.copy()
        token = values.pop("submission")
        action = f"booking:{pk}:payment"
        try:
            submit_once(actor=request.user, action=action, token=token,
                        save=lambda: finance.record_payment(actor=request.user, booking=booking, **values))
        except ValidationError as error:
            if hasattr(error, "error_dict"):
                for field, errors in error.message_dict.items():
                    form.add_error(field if field in form.fields else None, errors)
            else:
                form.add_error(None, error)
                form.data = form.data.copy()
                form.data["submission"] = submission_token(request.user, action)
        else:
            messages.success(request, "Payment recorded.")
            return redirect("owner:booking_detail", pk=booking.pk)
    return _detail(request, _booking(request, pk), form)
