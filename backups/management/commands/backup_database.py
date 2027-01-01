from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from backups.archive import BackupError, dump_database, encrypt
from backups.models import BackupRecord
from backups.storage import PREFIX, Bucket, read_settings


class Command(BaseCommand):
    help = 'Store an encrypted copy of the database in the backup bucket.'

    def handle(self, *args, **options):
        try:
            key = read_settings(['BACKUP_PUBLIC_KEY'])['BACKUP_PUBLIC_KEY']
            bucket = Bucket()
            data = encrypt(dump_database(), key)
            name = f'{PREFIX}{timezone.now():%Y-%m-%dT%H%M%SZ}.json.gz.age'
            bucket.upload(name, data)
        except BackupError as error:
            raise CommandError(error) from error
        BackupRecord.objects.create(name=name, size=len(data))
        self.stdout.write(f'Stored {name} ({len(data)} bytes)')
        call_command('db_summary', stdout=self.stdout)
