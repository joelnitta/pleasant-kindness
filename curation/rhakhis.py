"""Read curators and edits from Rhakhis, the WFO/PPG taxonomic database.

Read-only. Uses the public access that the Rhakhis web page itself uses when
nobody is logged in. If Rhakhis refuses a request, stop: don't retry or work
around it, but ask the Rhakhis team.
"""
import re
import time
from contextlib import contextmanager

import requests

URL = 'https://rhakhis-live.rbge.info'
TIMEOUT = (10, 60)
NAMES_PER_QUERY = 20
PAUSE = 1.5  # seconds between queries

CURATORS_QUERY = '''query {
  getPossibleEditors { name orcid taxaCurated { acceptedName { wfo } } }
}'''
EDIT_COUNTS_QUERY = '''query {
  month: getMostActiveUsers(limit: 1000, offset: 0, days: 30) {
    orcid activityCount
  }
  year: getMostActiveUsers(limit: 1000, offset: 0, days: 365) {
    orcid activityCount
  }
}'''


class RhakhisError(Exception):
    pass


def _find(pattern, text, what):
    match = re.search(pattern, text)
    if not match:
        raise RhakhisError(f'Could not find {what} on the Rhakhis page.')
    return match[1]


@contextmanager
def _connect():
    """Gives a function that sends a query and returns its data."""
    try:
        with requests.Session() as session:
            page = session.get(f'{URL}/', timeout=TIMEOUT)
            page.raise_for_status()
            path = _find(
                r'src="(?:\./|/)?(static/js/main\.[^"]+\.js)"', page.text,
                'the script',
            )
            script = session.get(f'{URL}/{path}', timeout=TIMEOUT)
            script.raise_for_status()
            token = _find(
                r'wfo_access_token:"([0-9a-f]+)"', script.text,
                'the public access token',
            )

            def send(query):
                response = session.post(
                    f'{URL}/api/gql.php', json={'query': query},
                    headers={'wfo_access_token': token}, timeout=TIMEOUT,
                )
                response.raise_for_status()
                return response.json()['data']

            yield send
    except requests.RequestException as error:
        raise RhakhisError(f'Could not read from Rhakhis: {error}') from error
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise RhakhisError('Rhakhis sent an unexpected answer.') from error


def _orcid(user):
    """The ORCID iD without the address in front of it."""
    return ((user and user['orcid']) or '').strip()[-19:]


def fetch_curators():
    """(name, ORCID iD, WFO IDs of the taxa they can edit) for each editor."""
    with _connect() as send:
        return [
            (
                ' '.join((editor['name'] or '').split()),
                _orcid(editor),
                {
                    taxon['acceptedName']['wfo']
                    for taxon in editor['taxaCurated'] or []
                    if taxon and taxon['acceptedName']
                },
            )
            for editor in send(CURATORS_QUERY)['getPossibleEditors']
        ]


def fetch_edit_counts():
    """{ORCID iD: number of names} for the last 30 and the last 365 days.

    Rhakhis counts the names that a person was the last to edit, in all plants.
    """
    with _connect() as send:
        data = send(EDIT_COUNTS_QUERY)
        return tuple(
            {_orcid(user): user['activityCount'] for user in data[period]}
            for period in ('month', 'year')
        )


def fetch_last_editors(wfo_ids):
    """Yields {WFO ID: ORCID iD of the last editor, or ''} for each query."""
    with _connect() as send:
        for start in range(0, len(wfo_ids), NAMES_PER_QUERY):
            if start:
                time.sleep(PAUSE)
            batch = wfo_ids[start:start + NAMES_PER_QUERY]
            data = send('query { ' + ' '.join(
                f'n{i}: getNameForWfoId(id: "{wfo_id}") '
                '{ lastEditor { orcid } }'
                for i, wfo_id in enumerate(batch)
            ) + ' }')
            yield {
                wfo_id: _orcid((data[f'n{i}'] or {}).get('lastEditor'))
                for i, wfo_id in enumerate(batch)
            }
