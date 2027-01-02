import re

from allauth.account.internal.userkit import filter_users_by_email
from django import forms

from .models import Member, MemberEmail, normalize_email

MAX_BYTES = 1024 * 1024


class MemberUploadForm(forms.Form):
    file = forms.FileField(label='CSV file')

    def clean_file(self):
        upload = self.cleaned_data['file']
        if upload.size > MAX_BYTES:
            raise forms.ValidationError('The file is larger than 1 MB.')
        try:
            return upload.read().decode('utf-8-sig')
        except UnicodeDecodeError:
            raise forms.ValidationError(
                'The file is not UTF-8. In Excel, save it as "CSV UTF-8".'
            )


def is_valid_orcid(orcid):
    """Check the format and the check digit (ISO 7064 11,2)."""
    if not re.fullmatch(r'\d{4}-\d{4}-\d{4}-\d{3}[\dX]', orcid):
        return False
    *digits, check = orcid.replace('-', '')
    total = 0
    for digit in digits:
        total = (total + int(digit)) * 2
    return '0123456789X'[(12 - total % 11) % 11] == check


class DetailsForm(forms.ModelForm):
    class Meta:
        model = Member
        fields = ['institution', 'other_institutions', 'country']
        labels = {
            'institution': 'Primary institution',
            'other_institutions': 'Other institutions',
        }
        help_texts = {'other_institutions': 'One per line.'}
        widgets = {
            'other_institutions': forms.Textarea(attrs={'rows': 3}),
            'country': forms.TextInput(attrs={'list': 'countries'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, label_suffix='', **kwargs)
    def clean_other_institutions(self):
        lines = self.cleaned_data['other_institutions'].splitlines()
        return '\n'.join(line.strip() for line in lines if line.strip())


class LeaderboardForm(forms.ModelForm):
    class Meta:
        model = Member
        fields = ['hide_from_leaderboard']
        labels = {'hide_from_leaderboard': 'Leave me out of the leaderboard'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, label_suffix='', **kwargs)


class EmailForm(forms.Form):
    """Ask for a new login address. It counts only once it is confirmed."""

    email = forms.EmailField(
        label='New email address', max_length=254,
        widget=forms.EmailInput(attrs={'autocomplete': 'email'}),
        help_text='We will send a link there to confirm that it is yours.',
    )
    password = forms.CharField(
        label='Your password', strip=False,
        widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}),
    )

    def __init__(self, *args, member, **kwargs):
        super().__init__(*args, label_suffix='', **kwargs)
        self.member = member

    def clean_email(self):
        email = normalize_email(self.cleaned_data['email'])
        user = self.member.user
        if email == normalize_email(user.email):
            raise forms.ValidationError('This is already your email address.')
        listed = MemberEmail.objects.filter(email=email).exclude(
            member=self.member
        )
        accounts = filter_users_by_email(email)
        if listed.exists() or any(other.pk != user.pk for other in accounts):
            raise forms.ValidationError(
                'Another member already uses this address. Please contact a '
                'coordinator if it is yours.'
            )
        return email

    def clean_password(self):
        if not self.member.user.check_password(self.cleaned_data['password']):
            raise forms.ValidationError('This is not your current password.')
