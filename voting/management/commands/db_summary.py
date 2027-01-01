from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import connection
from django.db.models import Max

from members.models import Member, MemberEmail
from voting.models import Ballot, Vote


class Command(BaseCommand):
    help = (
        'Summarize what is in the database, to compare a restored backup with '
        'the original. Never shows names or how anyone voted.'
    )

    def handle(self, *args, **options):
        database = connection.settings_dict
        last_vote = Vote.objects.aggregate(last=Max('updated_at'))['last']
        rows = [
            ('Database', database['HOST'] or database['NAME']),
            ('Members', Member.objects.count()),
            ('Member emails', MemberEmail.objects.count()),
            ('Members with an account',
             Member.objects.filter(user__isnull=False).count()),
            ('User accounts', get_user_model().objects.count()),
            ('Votes stored', Vote.objects.count()),
            ('Last vote saved',
             f'{last_vote:%Y-%m-%d %H:%M:%S} UTC' if last_vote else 'none'),
            ('Ballots', Ballot.objects.count()),
        ]
        for label, value in rows:
            self.stdout.write(f'{label}: {value}')
        for ballot in Ballot.objects.order_by('pk'):
            self.stdout.write(
                f'  {ballot} ({ballot.voting_period}, {ballot.status}): '
                f'{ballot.proposals.count()} proposals, '
                f'{ballot.count_voters()} voters'
            )
