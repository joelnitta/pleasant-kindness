from django.core.management.base import BaseCommand, CommandError

from curation.importer import UpdateError, update


class Command(BaseCommand):
    help = 'Update the unchecked names and curators from public PPG data.'

    def handle(self, *args, **options):
        try:
            result = update()
        except UpdateError as error:
            raise CommandError(error) from error
        self.stdout.write(f'Updated to {result}')
