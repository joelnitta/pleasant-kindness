from datetime import date, timedelta

from django import forms

from .models import Ballot, Vote, start_of_day
from .services import finished_months


class NewBallotForm(forms.Form):
    month = forms.TypedChoiceField(
        label='Proposals submitted in', coerce=date.fromisoformat
    )
    is_test = forms.BooleanField(
        label='Test only: does not count, and can be deleted', required=False
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['month'].choices = [
            (m.isoformat(), f'{m:%B %Y}') for m in finished_months()
        ]


class PastVotesForm(forms.Form):
    MAX_BYTES = 5 * 1024 * 1024
    file = forms.FileField(label='CSV file')

    def clean_file(self):
        upload = self.cleaned_data['file']
        if upload.size > self.MAX_BYTES:
            raise forms.ValidationError('The file is larger than 5 MB.')
        try:
            return upload.read().decode('utf-8-sig')
        except UnicodeDecodeError:
            raise forms.ValidationError('The file is not UTF-8.')


class DraftForm(forms.ModelForm):
    """Edit a draft. Dates are whole days in UTC, both included."""

    first_day = forms.DateField(
        label='First day of voting (UTC)',
        widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
    )
    last_day = forms.DateField(
        label='Last day of voting (UTC)',
        widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
    )
    remove = forms.ModelMultipleChoiceField(
        label='Remove proposals',
        queryset=None,
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = Ballot
        fields = ['number']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        ballot = self.instance
        self.fields['first_day'].initial = ballot.opens_at.date()
        self.fields['last_day'].initial = ballot.last_day
        self.fields['remove'].queryset = ballot.proposals.all()
        if ballot.is_test:
            del self.fields['number']
        else:
            self.fields['number'].required = True

    def clean(self):
        data = super().clean()
        first, last = data.get('first_day'), data.get('last_day')
        if first and last:
            if last < first:
                self.add_error('last_day', 'This is before the first day.')
            else:
                self.instance.opens_at = start_of_day(first)
                self.instance.closes_at = start_of_day(
                    last + timedelta(days=1)
                )
        return data


class VoteForm(forms.Form):
    """One required question per proposal."""

    def __init__(self, *args, ballot, member, **kwargs):
        super().__init__(*args, **kwargs)
        self.proposals = list(ballot.proposals.all())
        previous = dict(
            Vote.objects.filter(member=member, proposal__ballot=ballot)
            .values_list('proposal_id', 'choice')
        )
        self.has_voted = bool(previous)
        for proposal in self.proposals:
            self.fields[f'proposal_{proposal.pk}'] = forms.ChoiceField(
                label=str(proposal),
                choices=Vote.Choice.choices,
                widget=forms.RadioSelect,
                initial=previous.get(proposal.pk),
                error_messages={
                    'required': 'Please choose Yes, No or Abstain.'
                },
            )

    def questions(self):
        return [(p, self[f'proposal_{p.pk}']) for p in self.proposals]

    def choices(self):
        return {
            p.pk: self.cleaned_data[f'proposal_{p.pk}'] for p in self.proposals
        }
