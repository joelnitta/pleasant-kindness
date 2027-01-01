"""Read taxonomic proposals from the public PPG GitHub repository."""
import logging
import os
from datetime import datetime

import requests

logger = logging.getLogger(__name__)

ISSUES_URL = 'https://api.github.com/repos/pteridogroup/ppg/issues'
LABEL = 'taxonomic proposal'


class GitHubError(Exception):
    pass


def fetch_proposals(month):
    """Open proposals submitted in the given month (UTC), oldest first."""
    headers = {'Accept': 'application/vnd.github+json'}
    # Optional: avoids the low rate limit for anonymous requests.
    token = os.environ.get('GITHUB_TOKEN', '').strip()
    if token:
        headers['Authorization'] = f'Bearer {token}'

    url = ISSUES_URL
    params = {'state': 'open', 'labels': LABEL, 'per_page': 100}
    issues = []
    try:
        while url:
            response = requests.get(
                url, params=params, headers=headers, timeout=10
            )
            response.raise_for_status()
            issues += response.json()
            url = response.links.get('next', {}).get('url')
            params = None  # already part of the next link
        proposals = []
        for issue in issues:
            created = datetime.fromisoformat(issue['created_at'])
            if 'pull_request' in issue:
                continue
            if (created.year, created.month) == (month.year, month.month):
                proposals.append({
                    'issue_number': issue['number'],
                    'title': issue['title'],
                    'url': issue['html_url'],
                })
    except (requests.RequestException, ValueError, KeyError, TypeError) as error:
        logger.warning('Could not read proposals from GitHub: %s', error)
        raise GitHubError(
            'Could not read the proposals from GitHub. Please try again later.'
        ) from error
    return sorted(proposals, key=lambda p: p['issue_number'])
