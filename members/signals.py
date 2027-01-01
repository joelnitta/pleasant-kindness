import logging

from allauth.account.signals import email_changed, email_confirmed
from django.db import transaction
from django.dispatch import receiver
from django.urls import reverse

from .models import Member, MemberEmail, normalize_email
from .notify import email_staff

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


@receiver(email_changed)
def tell_staff_about_new_address(
    sender, request, user, from_email_address, to_email_address, **kwargs
):
    """Staff keep the ourppg Google Group in step with the site."""
    member = Member.objects.filter(user=user).first()
    # There is no old address when a new account is verified.
    if member is None or from_email_address is None:
        return
    url = request.build_absolute_uri(
        reverse('admin:members_member_change', args=[member.pk])
    )
    email_staff(
        'members.change_member',
        'A PPG member has changed their email address',
        f'{member} has changed their email address on the members site.\n\n'
        f'Old: {from_email_address.email}\n'
        f'New: {to_email_address.email}\n\n'
        'Please update it in the ourppg Google Group too.\n\n'
        f'Member record: {url}\n',
    )
