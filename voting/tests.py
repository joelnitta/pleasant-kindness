from datetime import date, datetime, timedelta, timezone as dt_timezone
from io import StringIO
from unittest.mock import Mock, patch

import requests
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from members.models import Member

from . import services, texts
from .github import GitHubError, fetch_proposals
from .models import Ballot, Proposal, Vote, proposal_passes

JANUARY = datetime(2027, 1, 15, 12, tzinfo=dt_timezone.utc)
FEBRUARY = datetime(2027, 2, 15, tzinfo=dt_timezone.utc)
LAST_MOMENT = datetime(2027, 2, 28, 23, 59, 59, tzinfo=dt_timezone.utc)
MARCH = datetime(2027, 3, 1, tzinfo=dt_timezone.utc)
DECEMBER = date(2026, 12, 1)
FOUND = [
    {'issue_number': 183, 'title': 'Recognition of Pradopteris',
     'url': 'https://github.com/pteridogroup/ppg/issues/183'},
    {'issue_number': 184, 'title': 'Another proposal',
     'url': 'https://github.com/pteridogroup/ppg/issues/184'},
]


class VotingTestCase(TestCase):
    def setUp(self):
        self.at(JANUARY)

    def at(self, moment):
        """Set the time seen by the voting code."""
        for module in ['models', 'services']:
            # Only here: login sessions must keep using the real time.
            clock = Mock(now=Mock(return_value=moment))
            patcher = patch(f'voting.{module}.timezone', clock)
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_member(self, name, **kwargs):
        user = get_user_model().objects.create_user(name)
        return Member.objects.create(
            first_name=name, last_name='Test', user=user, **kwargs
        )

    def make_ballot(self, publish=True):
        with patch('voting.services.fetch_proposals', return_value=FOUND):
            ballot = services.create_ballot(DECEMBER)
        # Moved to February, so that tests can also look at it before it opens.
        ballot.opens_at = datetime(2027, 2, 1, tzinfo=dt_timezone.utc)
        ballot.closes_at = MARCH
        ballot.save()
        if publish:
            services.publish(ballot)
            ballot.refresh_from_db()
        return ballot

    def vote(self, ballot, member, *choices):
        ids = ballot.proposals.values_list('pk', flat=True)
        services.record_votes(ballot, member, dict(zip(ids, choices)))

    def post_vote(self, ballot, *choices):
        ids = ballot.proposals.values_list('pk', flat=True)
        return self.client.post(
            reverse('ballot_detail', args=[ballot.pk]),
            {f'proposal_{pk}': c for pk, c in zip(ids, choices)},
            follow=True,
        )


class PassRuleTests(SimpleTestCase):
    def test_two_thirds_rule(self):
        cases = {
            (2, 1): True, (40, 20): True, (3, 1): True, (1, 0): True,
            (39, 20): False, (1, 1): False, (0, 3): False, (0, 0): False,
        }
        for (yes, no), expected in cases.items():
            with self.subTest(yes=yes, no=no):
                self.assertEqual(proposal_passes(yes, no), expected)


class GitHubTests(SimpleTestCase):
    def issue(self, number, created, **extra):
        return {
            'number': number, 'title': f'T{number}', 'created_at': created,
            'html_url': f'https://github.com/x/{number}', **extra,
        }

    def response(self, issues, next_url=None):
        links = {'next': {'url': next_url}} if next_url else {}
        return Mock(json=Mock(return_value=issues), links=links)

    @patch('voting.github.requests.get')
    def test_keeps_only_proposals_from_the_month(self, get):
        get.side_effect = [
            self.response([
                self.issue(5, '2026-12-31T23:59:59Z'),
                self.issue(6, '2027-01-01T00:00:00Z'),
                self.issue(4, '2026-12-05T00:00:00Z', pull_request={}),
            ], next_url='https://api.github.com/page2'),
            self.response([
                self.issue(3, '2026-12-01T00:00:00Z'),
                self.issue(2, '2026-11-30T23:59:59Z'),
                self.issue(1, '2025-12-10T00:00:00Z'),
            ]),
        ]
        found = fetch_proposals(DECEMBER)
        self.assertEqual([p['issue_number'] for p in found], [3, 5])

    @patch('voting.github.requests.get', side_effect=requests.Timeout)
    def test_reports_failure(self, _get):
        with self.assertLogs('voting.github'), self.assertRaises(GitHubError):
            fetch_proposals(DECEMBER)


class BallotTests(VotingTestCase):
    def test_schedule_and_number(self):
        with patch('voting.services.fetch_proposals', return_value=FOUND):
            ballot = services.create_ballot(DECEMBER)
        self.assertEqual(ballot.number, 29)
        self.assertEqual(ballot.voting_period, 'January 2027')
        self.assertEqual(ballot.deadline, '31 January 2027, 23:59 UTC')
        self.assertEqual(ballot.proposals.count(), 2)
        services.publish(ballot)
        ballot.refresh_from_db()
        self.assertTrue(ballot.is_open)

    def test_test_ballot_with_real_proposals(self):
        with patch('voting.services.fetch_proposals', return_value=FOUND):
            test = services.create_ballot(DECEMBER, is_test=True)
            official = services.create_ballot(DECEMBER)
        self.assertEqual(str(test), 'Test ballot')
        self.assertEqual(test.voting_period, 'January 2027')
        self.assertEqual(test.proposals.count(), 2)
        self.assertEqual(official.number, 29)
        services.publish(test)
        self.vote(test, self.make_member('a'), 'yes', 'no')
        services.delete_ballot(test)
        self.assertEqual(Ballot.objects.get(), official)

    def test_numbers_continue(self):
        self.make_ballot()
        with patch('voting.services.fetch_proposals', return_value=FOUND):
            ballot = services.create_ballot(date(2026, 11, 1))
        self.assertEqual(ballot.number, 30)

    def test_refuses_repeated_empty_or_unfinished_months(self):
        self.make_ballot()
        with patch('voting.services.fetch_proposals', return_value=[]):
            for month in [DECEMBER, date(2026, 11, 1), date(2027, 1, 1)]:
                with self.subTest(month):
                    with self.assertRaises(services.BallotError):
                        services.create_ballot(month)
        self.assertEqual(Ballot.objects.count(), 1)

    def test_published_ballot_is_protected(self):
        ballot = self.make_ballot()
        with self.assertRaises(services.BallotError):
            services.delete_ballot(ballot)
        with self.assertRaises(services.BallotError):
            services.close_test_ballot(ballot)
        services.unpublish(ballot)
        services.publish(ballot)

        self.at(FEBRUARY)
        self.vote(ballot, self.make_member('a'), 'yes', 'no')
        with self.assertRaises(services.BallotError):
            services.unpublish(ballot)

    def test_cannot_finalize_early_or_twice(self):
        ballot = self.make_ballot()
        for moment in [JANUARY, FEBRUARY, LAST_MOMENT]:
            self.at(moment)
            with self.assertRaises(services.BallotError):
                services.finalize(ballot)
        self.at(MARCH)
        services.finalize(ballot)
        with self.assertRaises(services.BallotError):
            services.finalize(ballot)

    def test_count_and_texts(self):
        ballot = self.make_ballot()
        self.at(FEBRUARY)
        for name, first, second in [
            ('a', 'yes', 'abstain'), ('b', 'yes', 'abstain'),
            ('c', 'no', 'abstain'), ('d', 'abstain', 'abstain'),
        ]:
            self.vote(ballot, self.make_member(name), first, second)
        self.at(MARCH)
        services.finalize(ballot)
        ballot.refresh_from_db()
        first, second = ballot.proposals.all()
        self.assertEqual((first.yes, first.no, first.abstain), (2, 1, 1))
        self.assertTrue(first.passes)
        self.assertEqual((second.yes, second.no, second.abstain), (0, 0, 4))
        self.assertFalse(second.passes)
        self.assertEqual(ballot.voters, 4)
        self.assertEqual(
            texts.github_comment(first),
            'This proposal was voted on during PPG Ballot 29 (voting period '
            "February 2027). A total of 3 votes were cast. There were 2 'Yes' "
            "votes (66.7%) and 1 'No' votes (33.3%). The proposal passes.",
        )
        self.assertIn('does not pass', texts.result_email(ballot))


class VoteTests(VotingTestCase):
    def setUp(self):
        super().setUp()
        self.ballot = self.make_ballot()
        self.member = self.make_member('fern')
        self.client.force_login(self.member.user)

    def test_vote_and_change_it(self):
        self.at(FEBRUARY)
        self.assertContains(
            self.post_vote(self.ballot, 'yes', 'no'), 'vote has been saved'
        )
        self.at(LAST_MOMENT)
        response = self.post_vote(self.ballot, 'no', 'abstain')
        self.assertContains(response, 'Your current choices')
        self.assertEqual(
            list(Vote.objects.order_by('proposal__issue_number')
                 .values_list('member', 'choice')),
            [(self.member.pk, 'no'), (self.member.pk, 'abstain')],
        )

    def test_no_votes_outside_the_voting_period(self):
        for moment in [JANUARY, MARCH]:
            self.at(moment)
            response = self.post_vote(self.ballot, 'yes', 'yes')
            self.assertContains(response, 'was not saved')
        self.at(MARCH)
        services.finalize(self.ballot)
        self.post_vote(self.ballot, 'yes', 'yes')
        self.assertFalse(Vote.objects.exists())

    def test_every_answer_is_required_and_checked(self):
        self.at(FEBRUARY)
        self.assertContains(self.post_vote(self.ballot, 'yes'), 'Please choose')
        self.post_vote(self.ballot, 'yes', 'maybe')
        self.assertFalse(Vote.objects.exists())

    def test_list_shows_what_to_do(self):
        self.at(FEBRUARY)
        url = reverse('ballot_list')
        self.vote(self.ballot, self.make_member('moss'), 'yes', 'yes')
        self.assertContains(self.client.get(url), "You haven't voted yet")
        self.vote(self.ballot, self.member, 'yes', 'no')
        self.assertContains(self.client.get(url), 'You have voted')
        self.at(MARCH)
        self.assertContains(self.client.get(url), 'Result pending')
        services.finalize(self.ballot)
        ballot, = self.client.get(url).context['past']
        self.assertEqual(ballot.passed, 1)

    def test_only_active_members_can_vote(self):
        self.at(FEBRUARY)
        self.member.is_active = False
        self.member.save()
        self.assertEqual(
            self.post_vote(self.ballot, 'yes', 'yes').status_code, 403
        )
        self.client.logout()
        self.post_vote(self.ballot, 'yes', 'yes')
        outsider = get_user_model().objects.create_superuser('outsider')
        self.client.force_login(outsider)
        self.assertEqual(
            self.post_vote(self.ballot, 'yes', 'yes').status_code, 403
        )
        self.assertFalse(Vote.objects.exists())

    def test_drafts_are_hidden(self):
        services.unpublish(self.ballot)
        url = reverse('ballot_detail', args=[self.ballot.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertNotContains(
            self.client.get(reverse('ballot_list')), 'PPG Ballot 29'
        )

    def test_home_shows_what_to_do(self):
        self.at(JANUARY)
        self.assertContains(self.client.get('/'), 'opens on 1 February 2027')
        self.at(FEBRUARY)
        self.assertContains(self.client.get('/'), "You haven't voted yet")
        self.vote(self.ballot, self.make_member('moss'), 'yes', 'yes')
        self.assertContains(self.client.get('/'), "You haven't voted yet")
        self.vote(self.ballot, self.member, 'yes', 'no')
        self.assertContains(self.client.get('/'), 'You have voted')
        self.at(MARCH)
        page = self.client.get('/')
        self.assertContains(page, 'No ballot is open')
        self.assertNotContains(page, 'Count votes')
        self.assertNotContains(page, 'Latest result')
        services.finalize(self.ballot)
        self.assertContains(self.client.get('/'), '2 proposals, 1 passed')

    def test_home_reminds_managers_to_count(self):
        self.at(MARCH)
        manager = get_user_model().objects.create_superuser('manager')
        self.client.force_login(manager)
        self.assertContains(self.client.get('/'), 'Count votes')

    def test_database_allows_one_vote_per_member(self):
        self.at(FEBRUARY)
        self.vote(self.ballot, self.member, 'yes', 'yes')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Vote.objects.create(
                member=self.member, proposal=Proposal.objects.first(),
                choice='no',
            )
        with self.assertRaises(ProtectedError):
            self.member.delete()


class StaffTests(VotingTestCase):
    def setUp(self):
        super().setUp()
        self.manager = get_user_model().objects.create_superuser('manager')
        self.client.force_login(self.manager)

    def act(self, ballot, action):
        return self.client.post(
            reverse('ballot_action', args=[ballot.pk, action]), follow=True
        )

    def test_requires_permission(self):
        ballot = self.make_ballot(publish=False)
        staff = get_user_model().objects.create_user('staff', is_staff=True)
        self.client.force_login(staff)
        for name, args in [
            ('manage_ballots', []), ('manage_ballot', [ballot.pk]),
        ]:
            url = reverse(name, args=args)
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.act(ballot, 'publish').status_code, 403)
        staff.user_permissions.set(Permission.objects.filter(
            codename__in=['add_ballot', 'change_ballot']
        ))
        self.assertEqual(self.act(ballot, 'publish').status_code, 200)

    def test_whole_process(self):
        with patch('voting.services.fetch_proposals', return_value=FOUND):
            response = self.client.post(
                reverse('manage_ballots'), {'month': '2026-12-01'}, follow=True
            )
        self.assertContains(response, 'Recognition of Pradopteris')
        ballot = Ballot.objects.get()

        removed = ballot.proposals.get(issue_number=184)
        self.client.post(reverse('manage_ballot', args=[ballot.pk]), {
            'number': 35, 'first_day': '2027-02-02', 'last_day': '2027-02-20',
            'remove': [removed.pk],
        })
        ballot.refresh_from_db()
        self.assertEqual(ballot.number, 35)
        self.assertEqual(
            ballot.voting_period, '2 February 2027 to 20 February 2027'
        )
        self.assertEqual(ballot.proposals.count(), 1)

        self.assertContains(self.act(ballot, 'publish'), 'Announcement email')
        self.client.post(reverse('manage_ballot', args=[ballot.pk]), {
            'number': 99, 'first_day': '2027-02-02', 'last_day': '2027-02-20',
        })
        ballot.refresh_from_db()
        self.assertEqual(ballot.number, 35)

        self.at(MARCH)
        self.assertContains(self.act(ballot, 'finalize'), 'Comments for GitHub')

    def test_test_ballot(self):
        self.client.post(reverse('manage_ballots'), {'test': '1'})
        ballot = Ballot.objects.get()
        self.act(ballot, 'publish')
        ballot.refresh_from_db()
        self.assertTrue(ballot.is_open)
        self.vote(ballot, self.make_member('a'), 'yes', 'no', 'abstain')
        self.act(ballot, 'close')
        self.assertContains(self.act(ballot, 'finalize'), 'Does not pass')
        self.act(ballot, 'delete')
        self.assertFalse(Ballot.objects.exists() or Vote.objects.exists())
        self.assertEqual(services.next_ballot_number(), 29)

    def test_test_only_checkbox(self):
        with patch('voting.services.fetch_proposals', return_value=FOUND):
            self.client.post(
                reverse('manage_ballots'),
                {'month': '2026-12-01', 'is_test': 'on'},
            )
        ballot = Ballot.objects.get()
        self.assertTrue(ballot.is_test)
        self.assertIsNone(ballot.number)

    def test_github_problem_is_shown(self):
        with patch('voting.services.fetch_proposals',
                   side_effect=GitHubError('GitHub is down')):
            response = self.client.post(
                reverse('manage_ballots'), {'month': '2026-12-01'}, follow=True
            )
        self.assertContains(response, 'GitHub is down')

    def test_staff_never_see_who_voted_or_how(self):
        ballot = self.make_ballot()
        self.at(FEBRUARY)
        voter = self.make_member('Zephyrine')
        self.vote(ballot, voter, 'yes', 'no')
        self.assertFalse(admin.site.is_registered(Vote))
        self.assertNotIn('yes', str(Vote.objects.first()))

        url = reverse('manage_ballot', args=[ballot.pk])
        before = self.client.get(url)
        self.assertContains(before, '1 member has voted')
        self.assertNotContains(before, 'Zephyrine')
        self.vote(ballot, voter, 'no', 'yes')
        self.assertEqual(
            self.client.get(url).context['voters'], before.context['voters']
        )

        # A manager who is also a member sees only their own choices.
        Member.objects.create(
            first_name='Man', last_name='Ager', user=self.manager
        )
        page = self.client.get(reverse('ballot_detail', args=[ballot.pk]))
        self.assertNotContains(page, ' checked')
        self.assertNotContains(page, 'Zephyrine')

        # Nor does the admin reveal anything when a deletion is refused.
        page = self.client.get(
            reverse('admin:members_member_delete', args=[voter.pk])
        )
        for choice in ['yes', 'no']:
            self.assertNotContains(page, f'>{choice}<')
            self.assertNotContains(page, f'choice={choice}')


class DatabaseSummaryTests(VotingTestCase):
    def summary(self):
        out = StringIO()
        call_command('db_summary', stdout=out)
        return out.getvalue()

    def test_empty_database(self):
        self.assertIn('Last vote saved: none', self.summary())

    def test_counts_without_names_or_choices(self):
        ballot = self.make_ballot()
        self.at(FEBRUARY)
        self.vote(ballot, self.make_member('Zephyrine'), 'abstain', 'abstain')
        text = self.summary()
        self.assertIn('Votes stored: 2', text)
        self.assertIn(
            'PPG Ballot 29 (February 2027, published): 2 proposals, 1 voters',
            text,
        )
        for secret in ['zephyrine', 'abstain']:
            self.assertNotIn(secret, text.lower())
