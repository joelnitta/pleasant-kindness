import io
import json
import os
import tempfile
from datetime import datetime, timedelta
from io import StringIO
from unittest.mock import patch

import pyrage
from botocore.exceptions import EndpointConnectionError
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from members.models import Member, MemberEmail
from voting import services
from voting.models import Ballot, Vote

from .archive import dump_database
from .models import BackupRecord

IDENTITY = pyrage.x25519.Identity.generate()
ENV = {
    'BACKUP_PUBLIC_KEY': str(IDENTITY.to_public()),
    'BACKUP_BUCKET': 'test',
    'BACKUP_ENDPOINT': 'https://storage.invalid',
    'BACKUP_ACCESS_KEY_ID': 'id',
    'BACKUP_SECRET_ACCESS_KEY': 'secret',
}


class FakeClient:
    """Keeps files in memory, in pages of one to test listing."""

    def __init__(self):
        self.files = {}
        self.lose_bytes = 0

    def put_object(self, Bucket, Key, Body):
        self.files[Key] = Body

    def head_object(self, Bucket, Key):
        return {'ContentLength': len(self.files[Key]) - self.lose_bytes}

    def get_object(self, Bucket, Key):
        return {'Body': io.BytesIO(self.files[Key])}

    def list_objects_v2(self, Bucket, Prefix, ContinuationToken='0'):
        names = sorted(n for n in self.files if n.startswith(Prefix))
        index = int(ContinuationToken)
        return {
            'Contents': [{'Key': n} for n in names[index:index + 1]],
            'IsTruncated': index + 1 < len(names),
            'NextContinuationToken': str(index + 1),
        }


def saved_votes():
    """All votes, with times to the millisecond, as stored in backups."""
    votes = list(Vote.objects.order_by('pk').values())
    for vote in votes:
        for field, value in vote.items():
            if isinstance(value, datetime):
                vote[field] = value.isoformat(timespec='milliseconds')
    return votes


class BackupTests(TestCase):
    def setUp(self):
        self.client_ = FakeClient()
        for patcher in [
            patch.dict(os.environ, ENV),
            patch('backups.storage.boto3.client', return_value=self.client_),
        ]:
            patcher.start()
            self.addCleanup(patcher.stop)

        user = get_user_model().objects.create_user(
            'fern', 'fern@example.org', 'a-long-test-passphrase'
        )
        user.user_permissions.add(Permission.objects.get(codename='add_ballot'))
        self.member = Member.objects.create(
            first_name='Zoë', last_name='蕨', user=user
        )
        MemberEmail.objects.create(member=self.member, email='z@example.org')
        ballot = services.create_test_ballot()
        services.publish(ballot)
        ids = ballot.proposals.values_list('pk', flat=True)
        services.record_votes(
            ballot, self.member, dict(zip(ids, ['yes', 'no', 'abstain']))
        )

    def backup(self):
        out = StringIO()
        call_command('backup_database', stdout=out)
        return out.getvalue()

    def restore(self, source='latest', key=str(IDENTITY)):
        out = StringIO()
        with patch(
            'backups.management.commands.restore_backup.getpass',
            return_value=key,
        ):
            call_command('restore_backup', source, stdout=out)
        return out.getvalue()

    def empty_database(self):
        Vote.objects.all().delete()
        Ballot.objects.all().delete()
        Member.objects.all().delete()
        get_user_model().objects.all().delete()

    def test_everything_comes_back(self):
        votes = saved_votes()
        before = StringIO()
        call_command('db_summary', stdout=before)
        self.backup()
        self.empty_database()

        self.assertIn(before.getvalue(), self.restore())
        self.assertEqual(saved_votes(), votes)
        member = Member.objects.get()
        self.assertEqual(str(member), 'Zoë 蕨')
        self.assertEqual(member.emails.get().email, 'z@example.org')
        self.assertTrue(member.user.has_perm('voting.add_ballot'))
        self.assertEqual(
            authenticate(username='fern', password='a-long-test-passphrase'),
            member.user,
        )
        # New records must not clash with restored ones.
        Member.objects.create(first_name='New', last_name='Member')

    def test_restore_from_a_downloaded_file(self):
        self.backup()
        self.empty_database()
        with tempfile.NamedTemporaryFile() as file:
            file.write(next(iter(self.client_.files.values())))
            file.flush()
            self.restore(file.name)
        self.assertEqual(Vote.objects.count(), 3)

    def test_latest_is_the_newest(self):
        self.backup()
        self.client_.files['ppg-members-2020-01-01T000000Z.json.gz.age'] = b'x'
        self.client_.files['unrelated'] = b'x'
        self.empty_database()
        self.restore()
        self.assertEqual(Member.objects.count(), 1)

    def test_stored_file_is_unreadable(self):
        output = self.backup()
        data = next(iter(self.client_.files.values()))
        self.assertTrue(data.startswith(b'age-encryption.org/'))
        self.assertNotIn(b'example.org', data.split(b'\n---', 1)[1])
        self.assertNotIn('example.org', output)

    def test_wrong_key(self):
        self.backup()
        self.empty_database()
        for key in [str(pyrage.x25519.Identity.generate()), 'nonsense', '']:
            with self.subTest(key[:8]), self.assertRaises(CommandError):
                self.restore(key=key)
        self.assertFalse(Member.objects.exists())

    def test_never_overwrites_data(self):
        self.backup()
        with self.assertRaisesMessage(CommandError, 'already has data'):
            self.restore()

    def test_failed_backup_is_not_recorded(self):
        failures = {
            'incomplete': lambda: setattr(self.client_, 'lose_bytes', 1),
            'unreachable': lambda: setattr(
                self.client_, 'put_object', self.unreachable),
            'bad key': lambda: os.environ.update(BACKUP_PUBLIC_KEY='age1bad'),
            'missing setting': lambda: os.environ.pop('BACKUP_BUCKET'),
        }
        for name, cause in failures.items():
            cause()
            with self.subTest(name), self.assertRaises(CommandError):
                self.backup()
        self.assertFalse(BackupRecord.objects.exists())

    def unreachable(self, **kwargs):
        raise EndpointConnectionError(endpoint_url='https://storage.invalid')

    def test_health_page(self):
        def status():
            return self.client.get('/health/backup/').status_code

        self.assertEqual(status(), 503)
        self.backup()
        self.assertEqual(status(), 200)
        BackupRecord.objects.update(
            created_at=timezone.now() - timedelta(hours=31)
        )
        self.assertEqual(status(), 503)


class SnapshotTests(TransactionTestCase):
    def test_dump_outside_a_transaction(self):
        """As in real use, where Postgres is asked for a single snapshot."""
        Member.objects.create(first_name='Zoë', last_name='Fern')
        self.assertIn('Zoë', json.loads(dump_database())[-1]['fields'].values())
