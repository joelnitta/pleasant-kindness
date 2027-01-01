"""Taxonomic requests: read them from GitHub and email the right curators."""
import logging
import re
from datetime import datetime

import requests
from django.core.mail import EmailMessage

from members.models import Member
from voting.github import GitHubError, read_open_issues

from .curators import CuratorIndex
from .models import Genus, RequestNotice, TaxonomicRequest

logger = logging.getLogger(__name__)

PERMISSION = 'curation.change_taxonomicrequest'
LABEL = 'taxonomic request'
MAX_DESCRIPTION = 4000
# Headings in the issue form, in order, and the fields they are saved in. See
# .github/ISSUE_TEMPLATE/taxonomic-request.yml in pteridogroup/ppg.
SECTIONS = {
    'Name of the person(s) making the request': 'requested_by',
    'Name of taxon': 'names',
    'WFO ID': 'wfo_ids',
    'Type of change': 'change_type',
    'Description of change': 'description',
    'List the numbers of any related issues': None,
    'Code of Conduct': None,
}
# Only these headings count: a description can have headings of its own.
HEADING = re.compile(
    rf'^### ({"|".join(map(re.escape, SECTIONS))})[ \t]*$', re.MULTILINE
)


def read_sections(body):
    """The answers in the issue form. Empty if somebody removed a heading."""
    _, *parts = HEADING.split((body or '').replace('\r', ''))
    answers = dict(zip(parts[::2], parts[1::2]))
    return {
        field: re.sub(r'^_No response_$', '', answers.get(heading, '').strip())
        for heading, field in SECTIONS.items() if field
    }


def fetch_requests():
    """The fields of each open request."""
    try:
        return [
            {
                'issue_number': issue['number'],
                'title': issue['title'],
                'url': issue['html_url'],
                'author': issue['user']['login'] if issue['user'] else '',
                'submitted_at': datetime.fromisoformat(issue['created_at']),
                **read_sections(issue['body']),
            }
            for issue in read_open_issues(LABEL)
        ]
    except (requests.RequestException, ValueError, KeyError, TypeError) as error:
        logger.warning('Could not read requests from GitHub: %s', error)
        raise GitHubError(
            'Could not read the requests from GitHub.'
        ) from error


def address_of(member):
    """The address that the member logs in with, or the first one we have."""
    if member.user and member.user.email:
        return member.user.email
    first = min(member.emails.all(), key=lambda email: email.pk, default=None)
    return first.email if first else ''


class RecipientFinder:
    """Finds the closest curators of each genus and their email addresses."""

    def __init__(self):
        self.index = CuratorIndex()
        self.genera = Genus.objects.in_bulk(field_name='name')
        # Members with an account come last, so they win if two have the same iD.
        members = Member.objects.filter(is_active=True).exclude(orcid='')
        self.members = {
            member.orcid: member for member in sorted(
                members.select_related('user').prefetch_related('emails'),
                key=lambda member: member.user is not None,
            )
        }

    def add_to(self, item):
        """Add the curators to a request, by what can be done about them."""
        item.taxa, people = [], {}
        for name in item.genera:
            genus = self.genera.get(name)
            level = genus and self.index.closest(genus)
            item.taxa.append({'name': name, 'level': level})
            for curator in level['curators'] if level else []:
                people.setdefault(curator.orcid, (curator, []))[1].append(name)
        emailed = {notice.member_id for notice in item.notices.all()}
        item.to_email, item.no_address = [], []
        for curator, genera in people.values():
            member = self.members.get(curator.orcid)
            address = member and address_of(member)
            if not address:
                item.no_address.append({'curator': curator, 'genera': genera})
            elif member.pk not in emailed:
                item.to_email.append({
                    'member': member, 'genera': genera, 'address': address,
                    'is_author': bool(item.author) and (
                        member.github_username.lower() == item.author.lower()
                    ),
                })
        item.to_email.sort(key=lambda person: person['is_author'])


def message(item, person, reply_to):
    """The email to one curator. Nobody sees who else gets it."""
    genera = person['genera']
    genera = ' and '.join(filter(None, [', '.join(genera[:-1]), genera[-1]]))
    description = item.description
    if len(description) > MAX_DESCRIPTION:
        description = (
            f'{description[:MAX_DESCRIPTION]}...\n\n(Continued on GitHub.)'
        )
    details = '\n'.join(
        f'{label}: {value}' for label, value in [
            ('Requested by', item.requested_by or item.author),
            ('Names', item.names),
            ('Type of change', item.change_type),
        ] if value
    )
    body = f'''Dear {person['member'].greeting_name},

There is a new request to change names in PPG. You are getting this email because you are a curator of {genera}.

{item.title}
{item.url}

{details}

{description}

----

If you agree with the request, please make the change in Rhakhis (https://rhakhis-live.rbge.info/), and then add a comment to the request on GitHub to say that it is done. If you don't agree, or are not sure, please say so there.

If you can't use GitHub or need help with Rhakhis, just reply to this email.

Best wishes,
PPG Coordinating Committee
'''
    return EmailMessage(
        subject=f'PPG request #{item.issue_number}: {" ".join(item.title.split())}',
        body=body,
        to=[person['address']],
        reply_to=[reply_to] if reply_to else None,
    )


def notify(item, people, reply_to):
    """Email curators one by one. Returns the names emailed and not emailed."""
    sent, failed = [], []
    for person in people:
        member = person['member']
        # Saved first, so that a double click does not send it twice.
        notice, is_new = RequestNotice.objects.get_or_create(
            request=item, member=member
        )
        if not is_new:
            continue
        try:
            message(item, person, reply_to).send()
        except Exception:
            logger.exception('Could not email a curator about %s', item.url)
            notice.delete()
            failed.append(str(member))
        else:
            sent.append(str(member))
    if sent:
        item.status = TaxonomicRequest.Status.NOTIFIED
        item.save(update_fields=['status'])
    return sent, failed
