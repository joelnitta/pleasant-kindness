"""Add the ballots that were held with Google Forms.

The Yes and No counts are those posted on GitHub (data/past_ballots.json). The
individual votes, and the abstentions, which were not posted, come from a CSV
file that staff upload. Nothing here may report how a person voted.
"""
import csv
import io
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from django.db import transaction

from members.models import MemberEmail, normalize_email

from .models import Ballot, Proposal, Vote, start_of_day
from .services import add_months

RESULTS = Path(__file__).parent / 'data' / 'past_ballots.json'
COLUMNS = [
    'ballot_number', 'proposal', 'name', 'email', 'vote', 'timestamp',
]


@dataclass
class Plan:
    errors: list = field(default_factory=list)
    new_ballots: list = field(default_factory=list)
    votes: dict = field(default_factory=dict)  # to add
    already_there: int = 0
    repeated: int = 0
    matched: int = 0  # email addresses
    unmatched: list = field(default_factory=list)
    abstentions: Counter = field(default_factory=Counter)


def read_results():
    return json.loads(RESULTS.read_text(encoding='utf-8'))


def _read_rows(text, known, plan):
    """Valid rows as (ballot and issue number, email, choice, time, name)."""
    reader = csv.DictReader(io.StringIO(text, newline=''))
    missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        plan.errors.append(f"Missing columns: {', '.join(missing)}.")
        return []
    rows, bad = [], []
    for row in reader:
        try:
            key = int(row['ballot_number']), int(row['proposal'])
            email = normalize_email(row['email'])
            choice = Vote.Choice(row['vote'].strip().lower()).value
            voted_at = datetime.fromisoformat(row['timestamp'])
            if key not in known or not email or voted_at.tzinfo is None:
                raise ValueError
        except (AttributeError, TypeError, ValueError):
            bad.append(str(reader.line_num))
            continue
        name = (row['name'] or '').strip()
        rows.append((key, email, choice, voted_at, '' if name == 'NA' else name))
    if bad:
        plan.errors.append(
            f"{len(bad)} row{'s' if len(bad) > 1 else ''} can't be used, because "
            'the ballot, proposal, email, vote or time is missing or unknown. '
            f"See line {', '.join(bad[:10])}{' and others' if len(bad) > 10 else ''}."
        )
    absent = known - {row[0] for row in rows}
    if absent and not bad:
        names = ', '.join(str(issue) for _, issue in sorted(absent))
        plan.errors.append(f'There are no votes on these proposals: {names}.')
    return rows


def build_plan(text):
    """Compare the file with the database, without changing anything."""
    plan = Plan()
    results = read_results()
    known = {
        (ballot['number'], proposal['issue_number'])
        for ballot in results for proposal in ballot['proposals']
    }
    try:
        rows = _read_rows(text, known, plan)
    except csv.Error as error:
        plan.errors.append(f'This is not a valid CSV file: {error}.')
    if plan.errors:
        return plan

    numbers = [ballot['number'] for ballot in results]
    existing = set(
        Ballot.objects.filter(number__in=numbers)
        .values_list('number', flat=True)
    )
    plan.new_ballots = [b for b in results if b['number'] not in existing]

    stored = set(
        Vote.objects.filter(proposal__ballot__number__in=numbers).values_list(
            'proposal__ballot__number', 'proposal__issue_number', 'member'
        )
    )
    members = dict(MemberEmail.objects.values_list('email', 'member'))
    matched, unmatched = set(), {}
    # In order of time, so that the last of several votes is the one kept.
    for key, email, choice, voted_at, name in sorted(rows, key=lambda r: r[3]):
        if choice == Vote.Choice.ABSTAIN:
            plan.abstentions[key] += 1
        member = members.get(email)
        if member is None:
            person = unmatched.setdefault(
                email, {'email': email, 'name': '', 'ballots': set()}
            )
            person['name'] = name or person['name']
            person['ballots'].add(key[0])
            continue
        matched.add(email)
        if (*key, member) in stored:
            plan.already_there += 1
            continue
        plan.repeated += (*key, member) in plan.votes
        plan.votes[(*key, member)] = choice, voted_at
    plan.matched = len(matched)
    plan.unmatched = sorted(
        ({**p, 'ballots': sorted(p['ballots'])} for p in unmatched.values()),
        key=lambda p: (p['name'].casefold(), p['email']),
    )
    return plan


@transaction.atomic
def apply_plan(plan):
    """Add what is missing. Existing ballots and votes stay as they are."""
    if plan.errors:
        raise ValueError('Cannot apply an import that has errors')
    for entry in plan.new_ballots:
        month = date.fromisoformat(f"{entry['month']}-01")
        ballot = Ballot.objects.create(
            number=entry['number'],
            opens_at=start_of_day(month),
            closes_at=start_of_day(add_months(month, 1)),
            status=Ballot.Status.FINALIZED,
        )
        Proposal.objects.bulk_create(
            Proposal(
                ballot=ballot,
                url=f"https://github.com/pteridogroup/ppg/issues/{p['issue_number']}",
                abstain=plan.abstentions[ballot.number, p['issue_number']],
                **p,
            )
            for p in entry['proposals']
        )
    proposals = {
        (p.ballot.number, p.issue_number): p
        for p in Proposal.objects.filter(
            ballot__number__isnull=False
        ).select_related('ballot')
    }
    Vote.objects.bulk_create(
        [
            Vote(
                member_id=member, proposal=proposals[number, issue],
                choice=choice, updated_at=voted_at,
            )
            for (number, issue, member), (choice, voted_at) in plan.votes.items()
        ],
        batch_size=500,
    )
