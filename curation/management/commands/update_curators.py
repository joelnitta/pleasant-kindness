from django.core.management.base import BaseCommand, CommandError

from curation.importer import UpdateError, update_curators


class Command(BaseCommand):
    help = 'Update the curators from Rhakhis. Sends one query.'

    def handle(self, *args, **options):
        try:
            count = update_curators()
        except UpdateError as error:
            raise CommandError(error) from error
        self.stdout.write(f'Updated {count} curators')
