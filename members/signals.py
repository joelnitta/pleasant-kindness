import logging

from allauth.account.signals import email_confirmed
from django.db import transaction
from django.dispatch import receiver

from .models import Member, MemberEmail, normalize_email

logger = logging.getLogger(__name__)


@receiver(email_confirmed)
def link_account_to_member(sender, request, email_address, **kwargs):
    """Link an account to its member once it has proved it owns the address.

    Never replaces an existing link, so each member has at most one account
    and each account at most one member.
    """
    with transaction.atomic():
        match = MemberEmail.objects.filter(
            email=normalize_email(email_address.email)
        ).first()
        if match is None:
            # A member has changed their address on the settings page. The old
            # one stays in the list, so that imports still recognize them.
            member = Member.objects.filter(user=email_address.user).first()
            if member:
                MemberEmail.objects.create(
                    member=member, email=email_address.email
                )
            return
        member = Member.objects.select_for_update().get(pk=match.member_id)
        user = email_address.user
        if member.user_id == user.pk:
            return
        if member.user_id or Member.objects.filter(user=user).exists():
            logger.warning(
                'User %s verified an address of member %s, but one of them '
                'is already linked', user.pk, member.pk,
            )
            return
        member.user = user
        member.save(update_fields=['user'])
