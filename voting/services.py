"""Changes to ballots and votes.

Each change locks the ballot first and then checks its state, so that a vote
can never slip in while the ballot is being closed, counted or withdrawn.
"""
from datetime import date, timedelta

from django.db import transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from .github import fetch_proposals
from .models import (
    FIRST_BALLOT_NUMBER, Ballot, Proposal, Vote, start_of_day,
)


class BallotError(Exception):
    """A problem to show to the user."""


def add_months(month, count):
    index = month.year * 12 + month.month - 1 + count
    return date(index // 12, index % 12 + 1, 1)


def finished_months(count=12):
    """Recent months that are over, newest first."""
    this_month = timezone.now().date().replace(day=1)
    return [add_months(this_month, -n) for n in range(1, count + 1)]


def next_ballot_number():
    highest = Ballot.objects.aggregate(Max('number'))['number__max']
    return max((highest or 0) + 1, FIRST_BALLOT_NUMBER)


def _lock(ballot):
    return Ballot.objects.select_for_update().get(pk=ballot.pk)


def create_ballot(month, is_test=False):
    """Draft the ballot for proposals submitted in a month.

    They are discussed and voted on together during the following month.
    A test ballot has the same proposals and dates, but no number, and does
    not stop the official ballot for that month from being created.
    """
    if month not in finished_months():
        raise BallotError('That month is not over yet.')
    if not is_test and Ballot.objects.filter(submission_month=month).exists():
        raise BallotError(f'There is already a ballot for {month:%B %Y}.')
    proposals = fetch_proposals(month)
    if not proposals:
        raise BallotError(
            f'There are no open proposals from {month:%B %Y}, so no ballot '
            'is needed.'
        )
    with transaction.atomic():
        ballot = Ballot.objects.create(
            is_test=is_test,
            number=None if is_test else next_ballot_number(),
            submission_month=None if is_test else month,
            opens_at=start_of_day(add_months(month, 1)),
            closes_at=start_of_day(add_months(month, 2)),
        )
        Proposal.objects.bulk_create(
            Proposal(ballot=ballot, **proposal) for proposal in proposals
        )
    return ballot


@transaction.atomic
def create_test_ballot():
    """Draft a practice ballot with made-up proposals, open for a week."""
    today = timezone.now().date()
    ballot = Ballot.objects.create(
        is_test=True,
        opens_at=start_of_day(today),
        closes_at=start_of_day(today + timedelta(days=8)),
    )
    for number in range(1, 4):
        Proposal.objects.create(
            ballot=ballot,
            issue_number=number,
            title=f'Example proposal {number} (for testing only)',
            url='https://github.com/pteridogroup/ppg/issues',
        )
    return ballot


@transaction.atomic
def publish(ballot):
    ballot = _lock(ballot)
    if not ballot.is_draft:
        raise BallotError('Only a draft can be published.')
    if not ballot.proposals.exists():
        raise BallotError('The ballot has no proposals.')
    if ballot.closes_at <= timezone.now():
        raise BallotError('The last day of voting has already passed.')
    ballot.status = Ballot.Status.PUBLISHED
    ballot.save()


@transaction.atomic
def unpublish(ballot):
    ballot = _lock(ballot)
    if not ballot.is_published:
        raise BallotError('This ballot is not published.')
    if ballot.count_voters():
        raise BallotError('People have already voted on this ballot.')
    ballot.status = Ballot.Status.DRAFT
    ballot.save()


@transaction.atomic
def close_test_ballot(ballot):
    ballot = _lock(ballot)
    if not (ballot.is_test and ballot.is_open):
        raise BallotError('Only an open test ballot can be closed early.')
    ballot.closes_at = timezone.now()
    ballot.save()


@transaction.atomic
def delete_ballot(ballot):
    ballot = _lock(ballot)
    if not (ballot.is_draft or ballot.is_test):
        raise BallotError('A published ballot cannot be deleted.')
    if ballot.is_test:
        Vote.objects.filter(proposal__ballot=ballot).delete()
    ballot.delete()


@transaction.atomic
def record_votes(ballot, member, choices):
    """Save or replace a member's choices, given as {proposal pk: choice}."""
    ballot = _lock(ballot)
    if not ballot.is_open:
        raise BallotError('Voting is closed, so your vote was not saved.')
    proposals = {p.pk: p for p in ballot.proposals.all()}
    if set(choices) != set(proposals):
        raise BallotError('Please choose an answer for every proposal.')
    for pk, choice in choices.items():
        Vote.objects.update_or_create(
            member=member, proposal=proposals[pk],
            defaults={'choice': choice, 'updated_at': timezone.now()},
        )


@transaction.atomic
def finalize(ballot):
    """Count the votes and store the result. This cannot be undone."""
    ballot = _lock(ballot)
    if not ballot.is_closed:
        raise BallotError('Only a ballot whose voting has ended can be finalized.')
    counted = ballot.proposals.annotate(**{
        f'{choice}_votes': Count('votes', filter=Q(votes__choice=choice))
        for choice in Vote.Choice.values
    })
    for proposal in counted:
        for choice in Vote.Choice.values:
            setattr(proposal, choice, getattr(proposal, f'{choice}_votes'))
        proposal.save(update_fields=Vote.Choice.values)
    ballot.voters = ballot.count_voters()
    ballot.status = Ballot.Status.FINALIZED
    ballot.save()
