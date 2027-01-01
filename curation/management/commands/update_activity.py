from django.core.management.base import BaseCommand, CommandError

from curation.importer import UpdateError, update_activity


class Command(BaseCommand):
    help = 'Update the edits shown on the leaderboard, from Rhakhis.'

    def handle(self, *args, **options):
        try:
            active, checked = update_activity()
        except UpdateError as error:
            raise CommandError(error) from error
        self.stdout.write(
            f'Updated {active} active people and looked up {checked} names'
        )
