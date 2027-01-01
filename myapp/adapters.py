from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.models import EmailAddress
from allauth.core import context
from django.core.exceptions import ValidationError
from django.urls import reverse

from members.models import MemberEmail, normalize_email


class MemberAccountAdapter(DefaultAccountAdapter):
    def get_password_change_redirect_url(self, request):
        return reverse('index')

    def clean_email(self, email):
        """Accept only addresses of active members (signup, adding an email)."""
        email = normalize_email(super().clean_email(email))

        listed = MemberEmail.objects.select_related('member').filter(
            email=email, member__is_active=True
        ).first()
        if listed is None:
            raise ValidationError(
                'This email is not listed in the approved member directory.'
            )

        # One account per member, even if they have several listed addresses.
        # When this exact address already has an account, allauth handles it
        # by emailing the owner instead of showing an error.
        owner_id = listed.member.user_id
        request = context.request
        current_id = request.user.pk if request else None
        if (
            owner_id
            and owner_id != current_id
            and not EmailAddress.objects.filter(email__iexact=email).exists()
        ):
            raise ValidationError(
                'This member already has an account under another email '
                'address. Please log in with that address.'
            )

        return email
