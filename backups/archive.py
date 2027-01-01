"""Turn the database into an encrypted file and back.

Files are encrypted with age (https://age-encryption.org) for a public key, so
the server can write backups but cannot read them.
"""
import gzip
import json
import tempfile
from io import StringIO
from pathlib import Path

import pyrage
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, transaction

from members.models import Member
from voting.models import Ballot

# Recreated by migrations, temporary, or only about this server.
EXCLUDED = [
    'contenttypes', 'auth.permission', 'sessions', 'admin.logentry', 'backups',
    # Copies of data from elsewhere. Recreated by "manage.py update_names" and
    # "manage.py update_curators".
    'curation.curator', 'curation.curatedtaxon', 'curation.genus',
    'curation.uncheckedname',
]


class BackupError(Exception):
    """A problem to show to the person running the command."""


def dump_database():
    """All data as JSON, as it was at one moment."""
    out = StringIO()
    # Only possible at the start of a transaction (tests are already in one).
    can_set_isolation = (
        connection.vendor == 'postgresql' and not connection.in_atomic_block
    )
    with transaction.atomic():
        if can_set_isolation:
            with connection.cursor() as cursor:
                cursor.execute(
                    'SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'
                )
        call_command(
            'dumpdata', exclude=EXCLUDED, use_natural_foreign_keys=True,
            stdout=out,
        )
    text = out.getvalue()
    if not json.loads(text):
        raise BackupError('The database is empty, so nothing was backed up.')
    return text


def encrypt(text, public_key):
    try:
        recipient = pyrage.x25519.Recipient.from_str(public_key)
    except pyrage.RecipientError as error:
        raise BackupError(
            'BACKUP_PUBLIC_KEY is not a usable age key. Make one with '
            '"age-keygen -pq=false" and use the part starting with age1.'
        ) from error
    return pyrage.encrypt(gzip.compress(text.encode()), [recipient])


def decrypt(data, secret_key):
    try:
        identity = pyrage.x25519.Identity.from_str(secret_key.strip())
    except pyrage.IdentityError as error:
        raise BackupError(
            'That is not a secret key. It starts with AGE-SECRET-KEY-.'
        ) from error
    try:
        return gzip.decompress(pyrage.decrypt(data, [identity])).decode()
    except pyrage.DecryptError as error:
        raise BackupError('This key does not open this backup.') from error


def load_database(text):
    """Load a backup into an empty, migrated database."""
    models = [get_user_model(), Member, Ballot]
    if any(model.objects.exists() for model in models):
        raise BackupError(
            'This database already has data. Restore into an empty one.'
        )
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'backup.json'
        path.write_text(text)
        call_command('loaddata', str(path), verbosity=0)
