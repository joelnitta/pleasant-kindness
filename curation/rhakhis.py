"""Read the curators from Rhakhis, the WFO/PPG taxonomic editing database.

Read-only. Uses the public access that the Rhakhis web page itself uses when
nobody is logged in. If Rhakhis refuses a request, stop: don't retry or work
around it, but ask the Rhakhis team.
"""
import re

import requests

URL = 'https://rhakhis-live.rbge.info'
TIMEOUT = (10, 60)
QUERY = '''query {
  getPossibleEditors { name orcid taxaCurated { acceptedName { wfo } } }
}'''


class RhakhisError(Exception):
    pass


def _find(pattern, text, what):
    match = re.search(pattern, text)
    if not match:
        raise RhakhisError(f'Could not find {what} on the Rhakhis page.')
    return match[1]


def fetch_curators():
    """(name, ORCID iD, WFO IDs of the taxa they can edit) for each editor."""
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
            response = session.post(
                f'{URL}/api/gql.php', json={'query': QUERY},
                headers={'wfo_access_token': token}, timeout=TIMEOUT,
            )
            response.raise_for_status()
            editors = response.json()['data']['getPossibleEditors']
        return [
            (
                ' '.join((editor['name'] or '').split()),
                (editor['orcid'] or '').strip()[-19:],
                {
                    taxon['acceptedName']['wfo']
                    for taxon in editor['taxaCurated'] or []
                    if taxon and taxon['acceptedName']
                },
            )
            for editor in editors
        ]
    except requests.RequestException as error:
        raise RhakhisError(f'Could not read from Rhakhis: {error}') from error
    except (KeyError, TypeError, ValueError) as error:
        raise RhakhisError('Rhakhis sent an unexpected answer.') from error
