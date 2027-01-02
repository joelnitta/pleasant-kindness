"""Ballots on taxonomic proposals.

Individual choices must never be shown to anyone but the voter. Vote is
therefore not registered in the admin, and its text form omits the choice.
"""
from datetime import datetime, time, timedelta, timezone as dt_timezone

from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from members.models import Member

# Ballots 1-28 use Google Forms (28 is the vote of January 2027).
FIRST_BALLOT_NUMBER = 29
# Counted with a deadline that was 9 hours too early, by mistake. The posted
# results were kept, because no outcome would change.
BALLOTS_WITH_MISSED_VOTES = {1, 3, 4}


def start_of_day(date):
    return datetime.combine(date, time.min, tzinfo=dt_timezone.utc)


def proposal_passes(yes, no):
    """At least 2/3 of the Yes and No votes; abstentions do not count."""
    return yes > 0 and 3 * yes >= 2 * (yes + no)


class Ballot(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PUBLISHED = 'published', 'Published'
        FINALIZED = 'finalized', 'Finalized'

    number = models.PositiveIntegerField(unique=True, null=True, blank=True)
    is_test = models.BooleanField(default=False)
    submission_month = models.DateField(unique=True, null=True, blank=True)
    opens_at = models.DateTimeField()
    # Voting is possible until just before this moment.
    closes_at = models.DateTimeField()
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.DRAFT
    )
    # Not known for ballots held with Google Forms.
    voters = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ['-opens_at', '-pk']
        constraints = [
            models.CheckConstraint(
                name='ballot_closes_after_opening',
                condition=Q(closes_at__gt=F('opens_at')),
            ),
            models.CheckConstraint(
                name='ballot_number_unless_test',
                condition=Q(is_test=True, number__isnull=True)
                | Q(is_test=False, number__isnull=False),
            ),
        ]

    def __str__(self):
        return 'Test ballot' if self.is_test else f'PPG Ballot {self.number}'

    @property
    def is_draft(self):
        return self.status == self.Status.DRAFT

    @property
    def is_published(self):
        return self.status == self.Status.PUBLISHED

    @property
    def is_finalized(self):
        return self.status == self.Status.FINALIZED

    @property
    def is_open(self):
        return (
            self.is_published
            and self.opens_at <= timezone.now() < self.closes_at
        )

    @property
    def is_upcoming(self):
        return self.is_published and timezone.now() < self.opens_at

    @property
    def is_closed(self):
        """Voting is over but the result has not been finalized."""
        return self.is_published and timezone.now() >= self.closes_at

    @property
    def last_day(self):
        return (self.closes_at - timedelta(microseconds=1)).date()

    @property
    def deadline(self):
        last = self.closes_at - timedelta(microseconds=1)
        return f'{last.day} {last:%B %Y, %H:%M} UTC'

    @property
    def voting_period(self):
        """'February 2027', or explicit dates if it isn't a whole month."""
        first, last = self.opens_at.date(), self.last_day
        whole_month = (
            first.day == 1
            and (first.year, first.month) == (last.year, last.month)
            and (last + timedelta(days=1)).day == 1
        )
        if whole_month:
            return f'{first:%B %Y}'
        return f'{first.day} {first:%B %Y} to {last.day} {last:%B %Y}'

    @property
    def passed(self):
        """The number of proposals that passed, once the votes are counted."""
        return sum(proposal.passes for proposal in self.proposals.all())

    @property
    def missed_votes(self):
        return self.number in BALLOTS_WITH_MISSED_VOTES

    def has_vote_of(self, member):
        """Whether a member has voted, never how."""
        return Vote.objects.filter(
            member=member, proposal__ballot=self
        ).exists()

    def count_voters(self):
        return (
            Vote.objects.filter(proposal__ballot=self)
            .values('member').distinct().count()
        )


class Proposal(models.Model):
    ballot = models.ForeignKey(
        Ballot, on_delete=models.CASCADE, related_name='proposals'
    )
    issue_number = models.PositiveIntegerField()
    title = models.CharField(max_length=500)
    url = models.URLField()
    # Filled in when the ballot is finalized.
    yes = models.PositiveIntegerField(null=True, blank=True)
    no = models.PositiveIntegerField(null=True, blank=True)
    abstain = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ['issue_number']
        constraints = [
            models.UniqueConstraint(
                fields=['ballot', 'issue_number'],
                name='proposal_once_per_ballot',
            ),
        ]

    def __str__(self):
        return f'{self.issue_number}: {self.title}'

    @property
    def total(self):
        return self.yes + self.no

    @property
    def yes_percent(self):
        return self._percent(self.yes)

    @property
    def no_percent(self):
        return self._percent(self.no)

    def _percent(self, count):
        return f'{100 * count / self.total:.1f}'.removesuffix('.0') if self.total else '0'

    @property
    def passes(self):
        return proposal_passes(self.yes, self.no)

    @property
    def result(self):
        return 'passes' if self.passes else 'does not pass'


class Vote(models.Model):
    class Choice(models.TextChoices):
        YES = 'yes', 'Yes'
        NO = 'no', 'No'
        ABSTAIN = 'abstain', 'Abstain'

    # PROTECT: removing a member or proposal must not silently change a count.
    member = models.ForeignKey(
        Member, on_delete=models.PROTECT, related_name='+'
    )
    proposal = models.ForeignKey(
        Proposal, on_delete=models.PROTECT, related_name='votes'
    )
    choice = models.CharField(max_length=7, choices=Choice.choices)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['member', 'proposal'], name='one_vote_per_member'
            ),
            models.CheckConstraint(
                name='vote_choice_valid',
                condition=Q(choice__in=['yes', 'no', 'abstain']),
            ),
        ]

    def __str__(self):
        return f'Vote {self.pk}'
