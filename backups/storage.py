"""Backup files in an S3-compatible bucket, such as Cloudflare R2."""
import os

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .archive import BackupError

PREFIX = 'ppg-members-'
SETTINGS = [
    'BACKUP_ENDPOINT', 'BACKUP_BUCKET', 'BACKUP_ACCESS_KEY_ID',
    'BACKUP_SECRET_ACCESS_KEY',
]


def read_settings(names):
    values = {name: os.environ.get(name, '').strip() for name in names}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise BackupError(f"Set these variables first: {', '.join(missing)}")
    return values


class Bucket:
    def __init__(self):
        values = read_settings(SETTINGS)
        self.name = values['BACKUP_BUCKET']
        self.client = boto3.client(
            's3',
            endpoint_url=values['BACKUP_ENDPOINT'],
            aws_access_key_id=values['BACKUP_ACCESS_KEY_ID'],
            aws_secret_access_key=values['BACKUP_SECRET_ACCESS_KEY'],
            region_name='auto',
            config=Config(
                connect_timeout=10,
                read_timeout=60,
                retries={'total_max_attempts': 3},
                # Newer AWS-only checksums are not supported everywhere.
                request_checksum_calculation='when_required',
                response_checksum_validation='when_required',
            ),
        )

    def _call(self, method, **kwargs):
        try:
            return getattr(self.client, method)(Bucket=self.name, **kwargs)
        except (BotoCoreError, ClientError) as error:
            raise BackupError(f'Backup storage problem: {error}') from error

    def upload(self, name, data):
        """Store a file and check that all of it arrived."""
        self._call('put_object', Key=name, Body=data)
        stored = self._call('head_object', Key=name)['ContentLength']
        if stored != len(data):
            raise BackupError(
                f'Only {stored} of {len(data)} bytes were stored.'
            )

    def download(self, name):
        return self._call('get_object', Key=name)['Body'].read()

    def latest(self):
        names = []
        token = {}
        while True:
            page = self._call('list_objects_v2', Prefix=PREFIX, **token)
            names += [item['Key'] for item in page.get('Contents', [])]
            if not page.get('IsTruncated'):
                break
            token = {'ContinuationToken': page['NextContinuationToken']}
        if not names:
            raise BackupError('There are no backups in the bucket.')
        return max(names)  # names contain the time, so the last is newest
