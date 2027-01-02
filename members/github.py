"""Ask GitHub for public data."""
import os


def github_headers():
    headers = {'Accept': 'application/vnd.github+json'}
    # Optional: avoids the low rate limit for anonymous requests.
    token = os.environ.get('GITHUB_TOKEN', '').strip()
    if token:
        headers['Authorization'] = f'Bearer {token}'
    return headers
