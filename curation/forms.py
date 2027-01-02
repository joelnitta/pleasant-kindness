from django import forms
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from members.connect import SERVICES
from members.forms import clean_orcid

from .applications import available_taxa, can_edit, editable_taxa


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
        if member.orcid_is_verified:
            self.fields['orcid'].disabled = True
            self.fields['orcid'].help_text = format_html(
                'Verified. To change it, disconnect it in your '
                '<a href="{}#accounts">settings</a> first.', reverse('settings')
            )
        elif SERVICES['orcid'].is_available:
            self.fields['orcid'].help_text += format_html(
                ' To show that it is yours, connect it in your '
                '<a href="{}#accounts">settings</a> before you apply.',
                reverse('settings'),
            )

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
