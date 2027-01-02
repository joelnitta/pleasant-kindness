"""Prove that an ORCID iD or GitHub username belongs to a member.

The member signs in at the other site, which sends them back with a code. We
exchange it for their ID and keep nothing else. This is not a way to log in to
this site.
"""
import base64
import hashlib
import logging
import os
import secrets
from urllib.parse import urlencode

import requests
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.crypto import constant_time_compare

from .forms import is_valid_orcid
from .models import Member

logger = logging.getLogger(__name__)

SESSION_KEY = 'connect_account'
TIMEOUT = 8


class ConnectError(Exception):
    """The message is shown to the member."""


class Service:
    """A site that can tell us who a member is."""

    slug = name = id_name = field = verified_field = ''
    authorize_url = token_url = scope = ''

    @property
    def credentials(self):
        prefix = self.slug.upper()
        return tuple(
            os.environ.get(f'{prefix}_CLIENT_{part}', '').strip()
            for part in ('ID', 'SECRET')
        )

    @property
    def is_available(self):
        return all(self.credentials)

    def start(self, session, redirect_uri):
        """Remember this attempt, and return the address to send them to."""
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        session[SESSION_KEY] = {
            'service': self.slug, 'state': state, 'verifier': verifier,
        }
        challenge = hashlib.sha256(verifier.encode()).digest()
        query = {
            'client_id': self.credentials[0],
            'response_type': 'code',
            'redirect_uri': redirect_uri,
            'state': state,
            'code_challenge': (
                base64.urlsafe_b64encode(challenge).rstrip(b'=').decode()
            ),
            'code_challenge_method': 'S256',
        }
        if self.scope:
            query['scope'] = self.scope
        return f'{self.authorize_url}?{urlencode(query)}'

    def finish(self, session, query, redirect_uri):
        """The member's ID, from the parameters they came back with."""
        attempt = session.pop(SESSION_KEY, None) or {}
        if attempt.get('service') != self.slug or not constant_time_compare(
            attempt['state'], query.get('state', '')
        ):
            raise ConnectError(
                f'This link to connect {self.name} has expired. Please try again.'
            )
        if query.get('error') == 'access_denied':
            raise ConnectError(f'You did not connect {self.name}.')
        try:
            if query.get('error') or not query.get('code'):
                raise ValueError(f"error {query.get('error', '')[:100]!r}")
            client_id, client_secret = self.credentials
            response = requests.post(
                self.token_url,
                data={
                    'client_id': client_id,
                    'client_secret': client_secret,
                    'grant_type': 'authorization_code',
                    'code': query['code'],
                    'redirect_uri': redirect_uri,
                    'code_verifier': attempt['verifier'],
                },
                headers={'Accept': 'application/json'},
                timeout=TIMEOUT,
            )
            response.raise_for_status()
            return self.read_id(response.json())
        except (
            requests.RequestException, KeyError, TypeError, ValueError,
            ValidationError,
        ) as error:
            # Only the kind of error: details could contain a code or token.
            logger.warning(
                'Could not connect %s: %s', self.name, type(error).__name__
            )
            raise ConnectError(
                f'{self.name} did not confirm who you are. Please try again '
                'later.'
            ) from None

    def read_id(self, token):
        raise NotImplementedError


class Orcid(Service):
    slug, name, id_name = 'orcid', 'ORCID', 'ORCID iD'
    field, verified_field = 'orcid', 'verified_orcid'
    authorize_url = 'https://orcid.org/oauth/authorize'
    token_url = 'https://orcid.org/oauth/token'
    scope = '/authenticate'

    def read_id(self, token):
        if not is_valid_orcid(token['orcid']):
            raise ValueError('not an ORCID iD')
        return token['orcid']


class GitHub(Service):
    """Without a scope, we can only read what is public."""

    slug, name, id_name = 'github', 'GitHub', 'GitHub username'
    field, verified_field = 'github_username', 'verified_github_username'
    authorize_url = 'https://github.com/login/oauth/authorize'
    token_url = 'https://github.com/login/oauth/access_token'

    def read_id(self, token):
        response = requests.get(
            'https://api.github.com/user',
            headers={
                'Accept': 'application/vnd.github+json',
                'Authorization': f"Bearer {token['access_token']}",
            },
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        username = response.json()['login']
        Member._meta.get_field(self.field).run_validators(username)
        return username


SERVICES = {service.slug: service for service in (Orcid(), GitHub())}


@transaction.atomic
def save_verified(member, service, value):
    """Save a verified ID. Returns members who had only typed the same one."""
    same = Member.objects.select_for_update().exclude(pk=member.pk).filter(
        **{f'{service.field}__iexact': value}
    )
    others = list(same)
    if any(getattr(other, service.verified_field) == value for other in others):
        raise ConnectError(
            f'Another member has already connected this {service.id_name}. '
            'Please contact a coordinator if it is yours.'
        )
    for other in others:
        setattr(other, service.field, '')
        other.save(update_fields=[service.field])
    # A leftover from someone whose ID was changed by staff since.
    Member.objects.exclude(pk=member.pk).filter(
        **{service.verified_field: value}
    ).update(**{service.verified_field: ''})
    setattr(member, service.field, value)
    setattr(member, service.verified_field, value)
    member.save(update_fields=[service.field, service.verified_field])
    return others


def connections(member):
    """The services to show on the settings page."""
    rows = [
        {
            'service': service,
            'value': getattr(member, service.field),
            'verified': member.has_verified(service.field),
        }
        for service in SERVICES.values()
    ]
    return [
        row for row in rows if row['verified'] or row['service'].is_available
    ]
