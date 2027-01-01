import re

from django import forms
from django.utils.safestring import mark_safe

from members.models import Member

from .applications import available_taxa, can_edit, editable_taxa


def is_valid_orcid(orcid):
    """Check the format and the check digit (ISO 7064 11,2)."""
    if not re.fullmatch(r'\d{4}-\d{4}-\d{4}-\d{3}[\dX]', orcid):
        return False
    *digits, check = orcid.replace('-', '')
    total = 0
    for digit in digits:
        total = (total + int(digit)) * 2
    return '0123456789X'[(12 - total % 11) % 11] == check


def clean_orcid(value, member):
    """A valid ORCID iD that no other member uses."""
    orcid = value.rstrip('/')[-19:].upper()
    if not is_valid_orcid(orcid):
        raise forms.ValidationError(
            'This is not a valid ORCID iD. Please check it for typos.'
        )
    if Member.objects.exclude(pk=member.pk).filter(orcid=orcid).exists():
        raise forms.ValidationError(
            'Another member already uses this ORCID iD. Please contact a '
            'coordinator if it is yours.'
        )
    return orcid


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
        return clean_orcid(self.cleaned_data['orcid'], self.instance)


class ApplicationForm(forms.Form):
    orcid = forms.CharField(
        label='What is your ORCID iD?', max_length=60,
        help_text=mark_safe(
            'You need one to be a curator. You can get one at '
            '<a href="https://orcid.org/">orcid.org</a>.'
        ),
    )
    orcid_name = forms.CharField(
        label='Your name, exactly as it appears in your ORCID profile',
        max_length=300,
    )
    taxa = forms.CharField(
        label='Which taxa do you wish to curate?', max_length=1000,
        widget=forms.TextInput(attrs={'size': 50}),
        help_text='Enter names of accepted genera or families, without authors, '
                  'separated by commas. For example: Rhachidosorus, '
                  'Cystopteridaceae. You can add more later, so we recommend '
                  'starting with a small number.',
    )
    reason = forms.CharField(
        label='Why are you qualified to curate these taxa?', max_length=5000,
        widget=forms.Textarea(attrs={'rows': 5}),
    )
    logged_in = forms.BooleanField(
        label='I have logged in to Rhakhis with my ORCID iD at least once',
        help_text=mark_safe(
            'We cannot add you as a curator otherwise. '
            '<a href="https://rhakhis-live.rbge.info/">Open Rhakhis</a>'
        ),
    )
    conduct = forms.BooleanField(label=mark_safe(
        'I have read and agree to abide by the '
        '<a href="https://pteridogroup.github.io/coc.html">Code of Conduct</a>'
    ))
    guidelines = forms.BooleanField(label=mark_safe(
        'I have read and agree to abide by the <a href="https://pteridogroup.'
        'github.io/curators.html#guidelines-for-curators">Guidelines for '
        'Curators</a>'
    ))
    public = forms.BooleanField(
        label='I acknowledge that my name and ORCID iD will be listed publicly as '
              'a PPG curator',
    )

    def __init__(self, *args, member, **kwargs):
        super().__init__(*args, label_suffix='', **kwargs)
        self.member = member
        self.fields['orcid'].initial = member.orcid
        self.fields['orcid_name'].initial = str(member)

    def clean_orcid(self):
        return clean_orcid(self.cleaned_data['orcid'], self.member)

    def clean_taxa(self):
        """Turn the names into [WFO ID, rank, name] lists."""
        available = {
            name.lower(): lineage for name, lineage in available_taxa().items()
        }
        names = self.cleaned_data['taxa'].replace(';', ',').split(',')
        names = dict.fromkeys(' '.join(name.split()) for name in names)
        names.pop('', None)
        unknown = [name for name in names if name.lower() not in available]
        if unknown or not names:
            raise forms.ValidationError(
                'Not an accepted genus, family or order in PPG: '
                f'{", ".join(unknown) or "no names"}. Please check the spelling '
                'and leave out authors.'
            )
        lineages = [available[name.lower()] for name in names]
        assigned = editable_taxa(self.cleaned_data.get('orcid'))
        already = [
            lineage[0][2] for lineage in lineages if can_edit(lineage, assigned)
        ]
        if already:
            raise forms.ValidationError(
                f'You can already edit {", ".join(already)}. Please enter only '
                'taxa that are new for you.'
            )
        return list({lineage[0][0]: lineage[0] for lineage in lineages}.values())
