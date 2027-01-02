"""Import the member list from a CSV file.

build_plan() compares the file with the database without changing anything, so
staff can review the result. apply_plan() then saves it.
"""
import csv
import io
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction

from .models import Member, MemberEmail, normalize_email

REQUIRED_COLUMNS = ['first_name', 'last_name', 'email']
DETAIL_COLUMNS = ['first_name', 'last_name', 'institution', 'country', 'orcid']
# Members can edit these on the settings page.
MEMBER_COLUMNS = {'institution', 'country', 'orcid'}
ORCID_PREFIXES = ('https://orcid.org/', 'http://orcid.org/', 'orcid.org/')


@dataclass
class Entry:
    line: int
    member: Member
    emails: list
    changes: list = field(default_factory=list)

    @property
    def is_new(self):
        return self.member.pk is None


@dataclass
class Plan:
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    added: list = field(default_factory=list)
    changed: list = field(default_factory=list)
    unchanged: int = 0
    blank_rows: int = 0
    not_in_file: list = field(default_factory=list)
    kept: list = field(default_factory=list)

    @property
    def can_apply(self):
        return not self.errors and bool(self.added or self.changed)


def _row_emails(row):
    values = [row['email'], *row.get('other_emails', '').split(';')]
    return list(dict.fromkeys(e for e in map(normalize_email, values) if e))


def _name_key(member):
    return ' '.join(str(member).casefold().split())


def build_plan(text):
    plan = Plan()
    reader = csv.DictReader(io.StringIO(text.lstrip('\ufeff'), newline=''))
    try:
        columns = [(name or '').strip().lower() for name in reader.fieldnames or []]
        reader.fieldnames = columns
        missing = [c for c in REQUIRED_COLUMNS if c not in columns]
        if missing:
            plan.errors.append(f"Missing columns: {', '.join(missing)}.")
            return plan
        rows = [
            (reader.line_num, {
                key: (value or '').strip()
                for key, value in row.items() if isinstance(key, str)
            }, None in row)
            for row in reader
        ]
    except csv.Error as error:
        plan.errors.append(f'This is not a valid CSV file: {error}.')
        return plan

    known = {
        item.email: item.member
        for item in MemberEmail.objects.select_related('member')
    }
    seen_emails = {}
    seen_members = {}
    names = {_name_key(m): 'already in the database' for m in Member.objects.all()}

    for line, row, has_extra_cells in rows:
        if not any(row.values()) and not has_extra_cells:
            plan.blank_rows += 1
            continue

        problems = []
        if has_extra_cells:
            problems.append('has more cells than the header')
        for column in REQUIRED_COLUMNS:
            if not row[column]:
                problems.append(f'has no {column}')

        emails = _row_emails(row)
        for email in emails:
            try:
                validate_email(email)
            except ValidationError:
                problems.append(f'has an invalid email: {email}')
            if email in seen_emails:
                problems.append(
                    f'repeats {email} from line {seen_emails[email]}'
                )
            seen_emails.setdefault(email, line)

        matches = {known[e].pk: known[e] for e in emails if e in known}
        if len(matches) > 1:
            names = ', '.join(str(m) for m in matches.values())
            problems.append(f'has emails of different members: {names}')
        for pk in matches:
            if pk in seen_members:
                problems.append(
                    f'is the same member as line {seen_members[pk]}'
                )
            seen_members.setdefault(pk, line)

        member = next(iter(matches.values())) if matches else Member()
        changes = []
        for column in DETAIL_COLUMNS:
            value = row.get(column, '')
            if column == 'orcid':
                for prefix in ORCID_PREFIXES:
                    value = value.removeprefix(prefix)
                value = value.upper()
            old = getattr(member, column)
            # An empty cell never erases what is already recorded.
            if value and value != old:
                if (column == 'orcid' and member.orcid_is_verified) or (
                    member.details_edited_at and column in MEMBER_COLUMNS
                ):
                    plan.kept.append(
                        f'{member}: {column} stays {old or "(empty)"}, not {value}'
                    )
                    continue
                changes.append(f'{column}: {old or "(empty)"} → {value}')
                setattr(member, column, value)

        # Missing names are already reported above.
        try:
            member.clean_fields(exclude=['first_name', 'last_name', 'user'])
            for column in ['first_name', 'last_name']:
                Member._meta.get_field(column).run_validators(row[column])
        except ValidationError as error:
            problems.extend(error.messages)

        if problems:
            plan.errors.extend(
                f"Line {line}: {p.rstrip('.')}." for p in problems
            )
            continue

        new_emails = [e for e in emails if e not in known]
        entry = Entry(line, member, new_emails, changes)
        if entry.is_new:
            plan.added.append(entry)
            # Two records for one person would mean two accounts and two votes.
            key = _name_key(member)
            if key in names:
                plan.warnings.append(
                    f'Line {line}: {member} has the same name as a member '
                    f'{names[key]}.'
                )
            names.setdefault(key, f'on line {line}')
        elif changes or new_emails:
            entry.changes += [f'new email: {e}' for e in new_emails]
            plan.changed.append(entry)
        else:
            plan.unchanged += 1

    plan.not_in_file = list(
        Member.objects.filter(is_active=True).exclude(pk__in=seen_members)
    )
    return plan


@transaction.atomic
def apply_plan(plan):
    if plan.errors:
        raise ValueError('Cannot apply an import that has errors')
    for entry in plan.added + plan.changed:
        if entry.is_new:
            entry.member.save()
        else:
            entry.member.save(update_fields=DETAIL_COLUMNS)
        for email in entry.emails:
            MemberEmail.objects.create(member=entry.member, email=email)
