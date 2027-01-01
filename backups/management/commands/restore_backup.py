from getpass import getpass
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from backups.archive import BackupError, decrypt, load_database
from backups.storage import Bucket


class Command(BaseCommand):
    help = 'Load an encrypted backup into an empty database.'

    def add_arguments(self, parser):
        parser.add_argument(
            'source',
            help='A backup file, the name of a backup in the bucket, or '
                 '"latest" for the newest one in the bucket.',
        )

    def handle(self, *args, source, **options):
        try:
            path = Path(source)
            if path.is_file():
                data = path.read_bytes()
            else:
                bucket = Bucket()
                name = bucket.latest() if source == 'latest' else source
                self.stdout.write(f'Downloading {name}')
                data = bucket.download(name)
            # Typed in rather than passed as an argument or variable, so that
            # it is not kept in the command history or on the server.
            text = decrypt(data, getpass('Secret key (not shown): '))
            load_database(text)
        except BackupError as error:
            raise CommandError(error) from error
        self.stdout.write('Restored. The database now contains:')
        call_command('db_summary', stdout=self.stdout)
