"""Email staff about something that they need to act on."""
import logging

from django.contrib.auth import get_user_model
from django.core.mail import send_mail

logger = logging.getLogger(__name__)


def email_staff(permission, subject, body):
    """Email everyone who has a permission. Never raises an error.

    The change that the email is about is already saved by then.
    """
    try:
        staff = get_user_model().objects.with_perm(
            permission, backend='django.contrib.auth.backends.ModelBackend'
        )
        addresses = [user.email for user in staff if user.email]
        if addresses:
            send_mail(subject, body, None, addresses)
    except Exception:
        logger.exception('Could not email staff: %s', subject)
