from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac


SALT = "turfmate.finance.form"


def submission_token(actor, action):
    return signing.dumps([actor.pk, action, uuid4().hex], salt=SALT)


@transaction.atomic
def submit_once(*, actor, action, token, save):
    """Accept one request per signed form, sharing receipts across application workers."""
    lifetime = settings.SESSION_COOKIE_AGE
    try:
        owner_id, submitted_action, nonce = signing.loads(token or "", salt=SALT, max_age=lifetime)
    except (signing.BadSignature, ValueError) as error:
        raise ValidationError("This form has expired. Try submitting it again.") from error
    if owner_id != actor.pk or submitted_action != action:
        raise ValidationError("This form is no longer valid. Try submitting it again.")

    # Keep receipts separate from login sessions so unrelated session writes cannot replace them.
    key = "~m09" + salted_hmac(SALT, nonce).hexdigest()[:28]
    receipt, created = Session.objects.get_or_create(
        session_key=key, defaults={"expire_date": timezone.now() + timedelta(seconds=lifetime)},
    )
    if not created:
        return receipt.get_decoded()["result"]
    result = save()
    receipt.session_data = SessionStore().encode({"result": result.pk})
    receipt.save(update_fields=["session_data"])
    return result.pk
