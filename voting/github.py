"""Read issues from the public PPG GitHub repository."""
import logging
from datetime import datetime

import requests

from members.github import github_headers

logger = logging.getLogger(__name__)

ISSUES_URL = 'https://api.github.com/repos/pteridogroup/ppg/issues'
LABEL = 'taxonomic proposal'


class GitHubError(Exception):
    pass


def read_open_issues(label):
    """Open issues with a label. Errors are for the caller to handle."""
    url = ISSUES_URL
    params = {'state': 'open', 'labels': label, 'per_page': 100}
    issues = []
    while url:
        response = requests.get(
            url, params=params, headers=github_headers(), timeout=10
        )
        response.raise_for_status()
        issues += response.json()
        url = response.links.get('next', {}).get('url')
        params = None  # already part of the next link
    return [issue for issue in issues if 'pull_request' not in issue]


def fetch_proposals(month):
    """Open proposals submitted in the given month (UTC), oldest first."""
    try:
        proposals = []
        for issue in read_open_issues(LABEL):
            created = datetime.fromisoformat(issue['created_at'])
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
