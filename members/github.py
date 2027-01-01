"""Look up accounts on GitHub."""
import os

import requests

USERS_URL = 'https://api.github.com/users/'


def github_headers():
    headers = {'Accept': 'application/vnd.github+json'}
    # Optional: avoids the low rate limit for anonymous requests.
    token = os.environ.get('GITHUB_TOKEN', '').strip()
    if token:
        headers['Authorization'] = f'Bearer {token}'
    return headers


def find_username(username):
    """The username as GitHub writes it, or None if no person has it.

    Raises requests.RequestException if GitHub does not give an answer.
    """
    response = requests.get(
        USERS_URL + username, headers=github_headers(), timeout=5
    )
    if response.status_code == 404:
        return None
    response.raise_for_status()
    account = response.json()
    return account['login'] if account['type'] == 'User' else None
