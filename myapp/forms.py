from allauth.account.forms import ResetPasswordForm
from allauth.account.internal.userkit import filter_users_by_email


class MemberResetPasswordForm(ResetPasswordForm):
    """Password reset without the member list check that applies to signup.

    Anyone with an account can reset their password, and the response never
    reveals whether an address belongs to a member or has an account.
    """

    def clean_email(self):
        email = self.cleaned_data['email'].lower()
        self.users = filter_users_by_email(
            email, is_active=True, prefer_verified=True, for_login=True
        )
        return email
