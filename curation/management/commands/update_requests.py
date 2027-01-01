import os

from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse

from curation.importer import UpdateError, update_requests
from curation.taxonomic_requests import PERMISSION
from members.notify import email_staff


class Command(BaseCommand):
    help = (
        'Update the open taxonomic requests from GitHub and tell staff about '
        'new ones. Does not email curators.'
    )

    def handle(self, *args, **options):
        try:
            new = update_requests()
        except UpdateError as error:
            raise CommandError(error) from error
        self.stdout.write(f'Found {len(new)} new requests')
        site = os.environ.get('SITE_URL', '').strip().rstrip('/')
        if new and site:
            titles = '\n'.join(str(request) for request in new)
            email_staff(
                PERMISSION,
                'New PPG taxonomic requests',
                f'{titles}\n\nChoose which curators to email about them:\n\n'
                f'{site}{reverse("manage_requests")}\n',
            )
        elif new:
            self.stdout.write('SITE_URL is not set, so staff were not emailed')
