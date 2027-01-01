from io import StringIO
from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from members.models import Member

from . import importer, rhakhis
from .models import EditCount, ResolvedName
from .tests import (
    ANN, EDITORS, NAMES, ROSE, ZOE, CurationTestCase,
)

ADMIN = '0000-0003-4719-7472'


class LeaderboardTests(CurationTestCase):
    def setUp(self):
        super().setUp()
        self.editors = [*EDITORS, ('Ad Min', ADMIN, {'wfo-4100004643'})]
        ferns = 'wfo-4100003341'
        self.names = [
            {**NAMES[0], 'parentNameUsageID': ferns},
            {**NAMES[0], 'taxonID': ferns, 'taxonRank': 'class'}, *NAMES[1:],
        ]
        self.files[importer.NAMES_URL] = self.names
        self.counts = ({ZOE: 3}, {ZOE: 10, ANN: 20, ADMIN: 5000, ROSE: 70})
        self.last_editors = {}
        self.asked = []
        for name, fake in [
            ('fetch_edit_counts', lambda: self.counts),
            ('fetch_last_editors', self.fetch_last_editors),
        ]:
            patcher = patch(f'curation.importer.{name}', fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.update()
        user = get_user_model().objects.create_user('fern')
        Member.objects.create(first_name='A', last_name='B', user=user)
        self.client.force_login(user)

    def fetch_last_editors(self, wfo_ids):
        self.asked.append(wfo_ids)
        for wfo_id in wfo_ids:
            yield {wfo_id: self.last_editors.get(wfo_id, '')}

    def resolve(self, *numbers):
        """Mark these names as synonyms in the PPG data and update."""
        ids = {f'wfo-{number:010}' for number in numbers}
        self.files[importer.NAMES_URL] = [
            {**row, 'taxonomicStatus': 'synonym'}
            if row['taxonID'] in ids else row for row in self.names
        ]
        self.update()

    def update_activity(self):
        call_command('update_activity', stdout=StringIO())

    def page(self):
        return self.client.get('/leaderboard/')

    def ranking(self):
        return [
            (str(r['curator']), r['resolved'], r['year'], r['month'])
            for r in self.page().context['rows']
        ]

    def test_empty(self):
        self.assertContains(self.page(), 'no data yet')

    def test_edits(self):
        """Without administrators and people outside PPG."""
        self.update_activity()
        self.assertEqual(
            self.ranking(), [('Ann Moss', 0, 20, 0), ('Zoë Fern', 0, 10, 3)])
        self.assertContains(self.page(), '5,000')
        self.assertFalse(EditCount.objects.filter(orcid=ROSE).exists())
        self.assertEqual(self.asked, [])

    def test_curators_can_opt_out(self):
        member = Member.objects.create(
            first_name='Zoë', last_name='Fern', orcid=ZOE,
            hide_from_leaderboard=True)
        # Members without an ORCID iD make no difference.
        Member.objects.filter(first_name='A').update(hide_from_leaderboard=True)
        self.last_editors = {'wfo-0000000010': ZOE}
        self.resolve(10)
        self.update_activity()
        self.assertEqual(self.ranking(), [('Ann Moss', 0, 20, 0)])
        page = self.page()
        self.assertNotContains(page, 'Zoë Fern')
        self.assertEqual(page.context['resolved'], 1)
        self.assertEqual(page.context['resolved_by_others'], 1)
        member.hide_from_leaderboard = False
        member.save()
        self.assertEqual(self.ranking()[0], ('Zoë Fern', 1, 10, 3))

    def test_resolved_names_come_first(self):
        self.last_editors = {
            'wfo-0000000010': ZOE, 'wfo-0000000012': ZOE,
            'wfo-0000000015': ADMIN,
        }
        self.resolve(10, 12, 13, 15)
        self.update_activity()
        self.assertEqual(self.ranking()[0], ('Zoë Fern', 2, 10, 3))
        context = self.page().context
        self.assertEqual(
            (context['resolved'], context['resolved_by_others']), (4, 2))
        self.assertEqual(context['genera'], [
            {'name': 'Davallia', 'resolved': 2, 'unchecked': 1},
            {'name': 'Tectaria', 'resolved': 1, 'unchecked': 0},
        ])

    def test_removed_names_count_as_resolved(self):
        self.files[importer.NAMES_URL] = self.names[:-1]
        self.update()
        self.assertEqual(
            ResolvedName.objects.get().name, self.names[-1]['scientificName'])

    def test_unchecked_again(self):
        self.resolve(10)
        self.assertEqual(ResolvedName.objects.count(), 1)
        self.resolve()
        self.assertEqual(ResolvedName.objects.count(), 0)

    def test_each_name_is_looked_up_once_with_a_limit(self):
        self.resolve(10, 11, 12)
        with patch('curation.importer.MAX_LOOKUPS', 2):
            self.update_activity()
            self.update_activity()
            self.update_activity()
        self.assertEqual([len(ids) for ids in self.asked], [2, 1])

    def test_failure_keeps_the_old_counts(self):
        self.update_activity()
        with patch('curation.importer.fetch_edit_counts',
                   side_effect=rhakhis.RhakhisError('no')):
            with self.assertRaises(CommandError):
                self.update_activity()
        self.assertEqual(EditCount.objects.count(), 3)

    def test_members_only(self):
        Member.objects.all().delete()
        self.assertEqual(self.page().status_code, 403)


class RhakhisActivityTests(SimpleTestCase):
    def setUp(self):
        self.session = Mock()
        self.session.get.side_effect = [
            Mock(text='<script src="./static/js/main.1a.js"></script>'),
            Mock(text='x={wfo_access_token:"abc123"}'),
        ]
        for patcher in [
            patch('curation.rhakhis.requests.Session'),
            patch('curation.rhakhis.time.sleep'),
        ]:
            mock = patcher.start()
            self.addCleanup(patcher.stop)
            if patcher.attribute == 'Session':
                mock.return_value.__enter__.return_value = self.session

    def test_edit_counts(self):
        self.session.post.return_value.json.return_value = {'data': {
            'month': [],
            'year': [{'orcid': f'https://orcid.org/{ZOE}', 'activityCount': 4}],
        }}
        self.assertEqual(rhakhis.fetch_edit_counts(), ({}, {ZOE: 4}))

    def test_last_editors(self):
        self.session.post.return_value.json.side_effect = [
            {'data': {'n0': {'lastEditor': {'orcid': ZOE}},
                      'n1': {'lastEditor': None}}},
            {'data': {'n0': None}},
        ]
        with patch('curation.rhakhis.NAMES_PER_QUERY', 2):
            self.assertEqual(
                list(rhakhis.fetch_last_editors(['a', 'b', 'c'])),
                [{'a': ZOE, 'b': ''}, {'c': ''}])

    def test_refusal_stops(self):
        refused = Mock()
        refused.raise_for_status.side_effect = requests.HTTPError('403')
        self.session.post.return_value = refused
        with patch('curation.rhakhis.NAMES_PER_QUERY', 1), \
                self.assertRaises(rhakhis.RhakhisError):
            list(rhakhis.fetch_last_editors(['a', 'b']))
        self.assertEqual(self.session.post.call_count, 1)
