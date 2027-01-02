from datetime import date, datetime, timezone as dt_timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase

from members.models import Member, MemberEmail

from . import past, services
from .models import Ballot, Proposal, Vote

HEADER = ('ballot_number,voting_period,proposal,title,name,email,vote,'
          'timestamp,on_mailing_list,after_deadline\n')
RESULTS = [
    {'number': 1, 'month': '2023-07', 'proposals': [
        {'issue_number': 4, 'title': 'Recognize Examplea', 'yes': 64, 'no': 2},
        {'issue_number': 9, 'title': 'Sink Sampleopteris', 'yes': 20, 'no': 25},
    ]},
    {'number': 2, 'month': '2023-12', 'proposals': [
        {'issue_number': 12, 'title': 'Recognize Demofilix', 'yes': 5, 'no': 1},
    ]},
]


def row(ballot, issue, email, vote, time='2023-07-10T08:00:00Z', name='NA'):
    return f'{ballot},July 2023,{issue},T,{name},{email},{vote},{time},TRUE,FALSE\n'


FILE = HEADER + (
    row(1, 4, 'Fern@Example.org', 'Yes') + row(1, 9, 'fern@example.org', 'Abstain')
    + row(1, 4, 'moss@example.org', 'No')
    + row(2, 12, 'moss@example.org', 'Yes')
    + row(1, 9, 'old@example.org', 'Abstain', name='<b>Zoe</b> Kim')
)


class ResultsFileTests(SimpleTestCase):
    def test_results(self):
        results = past.read_results()
        self.assertEqual([b['number'] for b in results], list(range(1, 28)))
        issues = [p['issue_number'] for b in results for p in b['proposals']]
        self.assertEqual((len(issues), len(set(issues))), (87, 87))
        for ballot in results:
            date.fromisoformat(f"{ballot['month']}-01")
            for proposal in ballot['proposals']:
                self.assertEqual(
                    set(proposal), {'issue_number', 'title', 'yes', 'no'})
                self.assertNotIn('PASSED', proposal['title'])


class PastVotesTests(TestCase):
    url = '/staff/ballots/import/'

    def setUp(self):
        patcher = patch('voting.past.read_results', return_value=RESULTS)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.fern, self.moss = self.make('fern'), self.make('moss')
        self.manager = get_user_model().objects.create_superuser('manager')
        self.client.force_login(self.manager)

    def make(self, name):
        member = Member.objects.create(
            first_name=name.title(), last_name='Test',
            user=get_user_model().objects.create_user(name))
        MemberEmail.objects.create(member=member, email=f'{name}@example.org')
        return member

    def upload(self, text=FILE, **data):
        return self.client.post(self.url, {
            'file': SimpleUploadedFile('v.csv', text.encode()), **data})

    def choices(self, member):
        return dict(Vote.objects.filter(member=member).values_list(
            'proposal__issue_number', 'choice'))

    def test_check_saves_nothing(self):
        response = self.upload()
        self.assertContains(response, 'Nothing has been saved yet')
        self.assertContains(response, '4 votes to add')
        self.assertFalse(Ballot.objects.exists())

    def test_import(self):
        response = self.upload(save='1')
        self.assertContains(response, '2 ballots added')
        self.assertContains(response, 'old@example.org')
        self.assertNotContains(response, '<b>Zoe')
        for choice in ['Yes<', 'Abstain', 'yes,', 'abstain,']:
            self.assertNotContains(response, choice)
        first, last = Ballot.objects.order_by('number')
        self.assertTrue(first.is_finalized)
        self.assertEqual(
            (first.voting_period, last.voting_period),
            ('July 2023', 'December 2023'))
        # Posted counts, and abstentions of everyone in the file.
        self.assertEqual(
            list(first.proposals.values_list('yes', 'no', 'abstain')),
            [(64, 2, 0), (20, 25, 2)])
        self.assertEqual(self.choices(self.fern), {4: 'yes', 9: 'abstain'})
        self.assertEqual(self.choices(self.moss), {4: 'no', 12: 'yes'})
        self.assertEqual(
            Vote.objects.first().updated_at,
            datetime(2023, 7, 10, 8, tzinfo=dt_timezone.utc))

    def test_second_import_adds_only_what_was_missing(self):
        self.upload(save='1')
        before = set(Vote.objects.values_list('pk', 'choice'))
        self.assertContains(self.upload(save='1'), '4 votes already there')
        self.assertEqual(Ballot.objects.count(), 2)
        MemberEmail.objects.create(member=self.moss, email='old@example.org')
        self.assertNotContains(self.upload(save='1'), 'Not matched to a member')
        after = set(Vote.objects.values_list('pk', 'choice'))
        self.assertEqual((before <= after, len(after)), (True, 5))
        self.assertEqual(Proposal.objects.get(issue_number=9).abstain, 2)

    def test_last_vote_of_a_member_with_two_addresses_wins(self):
        MemberEmail.objects.create(member=self.fern, email='f2@example.org')
        text = FILE + row(
            1, 4, 'f2@example.org', 'No', time='2023-07-09T08:00:00Z')
        self.assertContains(self.upload(text, save='1'), '1 earlier vote left')
        self.assertEqual(self.choices(self.fern)[4], 'yes')

    def test_bad_files_are_refused(self):
        for text, problem in [
            ('a,b\n1,2\n', 'Missing columns'), ('', 'file is empty'),
            (HEADER, 'no votes on these proposals'),
            (FILE + row(1, 99, 'fern@example.org', 'Yes'), 'line 7'),
            (FILE + row(1, 4, 'x@example.org', 'Maybe'), '1 row can&#x27;t'),
            (FILE + row(1, 4, '', 'Yes'), 'line 7'),
            (FILE + row(1, 4, 'x@example.org', 'Yes', time='soon'), 'line 7'),
            (FILE + '1,2\n', 'line 7'),
        ]:
            with self.subTest(problem=problem, text=text[-60:]):
                response = self.upload(text, save='1')
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, problem)
                self.assertFalse(Ballot.objects.exists())

    def test_members_see_results_and_only_their_own_vote(self):
        self.upload(save='1')
        ballot = Ballot.objects.get(number=1)
        for member, own in [(self.fern, ['Yes', 'Abstain']),
                            (self.moss, ['No', 'No vote'])]:
            self.client.force_login(member.user)
            self.assertContains(self.client.get('/ballots/'), 'PPG Ballot 1')
            response = self.client.get(f'/ballots/{ballot.pk}/')
            self.assertContains(response, '64 (97%)')
            self.assertContains(response, 'Does not pass')
            self.assertContains(response, 'Your vote')
            self.assertNotContains(response, 'None')
            self.assertEqual(
                [p.own_vote for p in response.context['proposals']], own)
        # Staff pages never show votes, not even to a member who is staff.
        self.client.force_login(self.manager)
        self.assertNotContains(
            self.client.get(f'/staff/ballots/{ballot.pk}/'), 'Your vote')

    def test_note_about_missed_votes(self):
        self.upload(save='1')
        self.client.force_login(self.fern.user)
        for number, shown in [(1, True), (2, False)]:
            ballot = Ballot.objects.get(number=number)
            page = self.client.get(f'/ballots/{ballot.pk}/').content.decode()
            self.assertEqual('last 9 hours were missed' in page, shown)
        self.assertEqual(
            {n for n in range(1, 40) if Ballot(number=n).missed_votes}, {1, 3, 4})

    def test_new_ballots_do_not_reuse_a_google_forms_number(self):
        self.upload(save='1')
        self.assertEqual(services.next_ballot_number(), 29)

    def test_needs_both_permissions(self):
        helper = get_user_model().objects.create_user('helper', is_staff=True)
        helper.user_permissions.set(Permission.objects.filter(
            codename__in=['add_ballot', 'change_ballot']))
        for user in [helper, self.fern.user]:
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.upload(save='1').status_code, 403)
        self.assertFalse(Ballot.objects.exists())
