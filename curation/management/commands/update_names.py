from django.core.management.base import BaseCommand, CommandError

from curation.importer import UpdateError, update_names


class Command(BaseCommand):
    help = 'Update the unchecked names and genera from public PPG data.'

    def handle(self, *args, **options):
        try:
            result = update_names()
        except UpdateError as error:
            raise CommandError(error) from error
        self.stdout.write(f'Updated to {result}')
