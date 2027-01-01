import re

from django import forms

from members.models import Member


def is_valid_orcid(orcid):
    """Check the format and the check digit (ISO 7064 11,2)."""
    if not re.fullmatch(r'\d{4}-\d{4}-\d{4}-\d{3}[\dX]', orcid):
        return False
    *digits, check = orcid.replace('-', '')
    total = 0
    for digit in digits:
        total = (total + int(digit)) * 2
    return '0123456789X'[(12 - total % 11) % 11] == check


class OrcidForm(forms.ModelForm):
    # Long enough for a full https://orcid.org/... address.
    orcid = forms.CharField(
        label='ORCID iD', max_length=60,
        help_text='For example, 0000-0002-1825-0097.',
    )

    class Meta:
        model = Member
        fields = ['orcid']

    def clean_orcid(self):
        orcid = self.cleaned_data['orcid'].rstrip('/')[-19:].upper()
        if not is_valid_orcid(orcid):
            raise forms.ValidationError(
                'This is not a valid ORCID iD. Please check it for typos.'
            )
        others = Member.objects.exclude(pk=self.instance.pk)
        if others.filter(orcid=orcid).exists():
            raise forms.ValidationError(
                'Another member already uses this ORCID iD. Please contact a '
                'coordinator if it is yours.'
            )
        return orcid
