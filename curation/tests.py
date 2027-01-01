import csv
import io
from datetime import timedelta
from io import StringIO
from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from members.models import Member, MemberEmail

from . import importer
from .curators import CuratorIndex
from .models import (
    CuratedTaxon, Curator, DataUpdate, Genus, UncheckedName,
)
from .rhakhis import RhakhisError, fetch_curators
from .views import genera_of

TODAY = timezone.now().date()
NEW = TODAY.isoformat()
OLD = (TODAY - timedelta(days=400)).isoformat()


def taxon(pk, name, rank, status, parent='NA', accepted='NA', created=OLD):
    return {
        'taxonID': f'wfo-{pk:010}', 'scientificName': name,
        'scientificNameAuthorship': 'L.', 'taxonRank': rank,
        'parentNameUsageID': parent if parent == 'NA' else f'wfo-{parent:010}',
        'namePublishedIn': 'Sp. Pl.', 'taxonomicStatus': status,
        'acceptedNameUsageID':
            accepted if accepted == 'NA' else f'wfo-{accepted:010}',
        'created': created, 'modified': created,
    }


NAMES = [
    taxon(1, 'Davalliaceae', 'family', 'accepted'),
    taxon(2, 'Davallia', 'genus', 'accepted', parent=1),
    taxon(3, 'Davallia sect. Humata', 'section', 'accepted', parent=2),
    taxon(4, 'Humata', 'genus', 'synonym', accepted=3),
    taxon(5, 'Tectaria', 'genus', 'accepted'),
    taxon(6, 'Aspidium', 'genus', 'synonym', accepted=2),
    taxon(7, 'Aspidium', 'genus', 'synonym', accepted=5),
    taxon(10, 'Davallia nova', 'species', 'unchecked', created=NEW),
    taxon(11, 'Davallia nova var. alba', 'variety', 'unchecked'),
    taxon(12, 'Humata repens', 'species', 'unchecked'),
    taxon(13, 'Aspidium filix', 'species', 'unchecked'),
    taxon(14, 'Mystery plant', 'species', 'unchecked'),
    taxon(15, 'Tectaria rara', 'species', 'unchecked'),
]
DAVALLIACEAE, DAVALLIA, TECTARIA, ROSACEAE = (
    f'wfo-{pk:010}' for pk in (1, 2, 5, 999)
)
ZOE, ANN, ROSE = (
    '0000-0002-1825-0097', '0000-0001-5109-3700', '0000-0002-1694-233X'
)
EDITORS = [
    ('Zoë Fern', ZOE, {DAVALLIA}),
    ('Ann Moss', ANN, {DAVALLIACEAE, ROSACEAE}),
    ('Rose Flower', ROSE, {ROSACEAE}),
    ('No Orcid', '', {TECTARIA}),
]


class CurationTestCase(TestCase):
    def setUp(self):
        self.files = {importer.NAMES_URL: NAMES}
        self.editors = EDITORS
        for patcher in [
            patch('curation.importer.requests.get', self.get),
            patch('curation.importer.MIN_NAMES', 5),
            patch('curation.importer.MIN_CURATORS', 2),
            patch('curation.importer.fetch_curators', lambda: self.editors),
        ]:
            patcher.start()
            self.addCleanup(patcher.stop)

    def get(self, url, **kwargs):
        rows = self.files[url]
        if isinstance(rows, Exception):
            raise rows
        out = io.StringIO()
        writer = csv.DictWriter(out, rows[0])
        writer.writeheader()
        writer.writerows(rows)
        return Mock(content=out.getvalue().encode())

    def update(self):
        call_command('update_names', stdout=StringIO())
        call_command('update_curators', stdout=StringIO())


class ImporterTests(CurationTestCase):
    def test_update(self):
        self.update()
        self.assertEqual(UncheckedName.objects.count(), 6)
        davallia = Genus.objects.get(name='Davallia')
        self.assertEqual(davallia.family, 'Davalliaceae')
        self.assertEqual(davallia.lineage, [
            [DAVALLIA, 'genus', 'Davallia'],
            [DAVALLIACEAE, 'family', 'Davalliaceae'],
        ])
        self.assertEqual(DataUpdate.objects.get().data_date, TODAY)

    def test_genus_of_old_names(self):
        """Through a synonym if it is clear, otherwise left empty."""
        self.update()
        genera = dict(
            UncheckedName.objects.values_list('genus_name', 'genus__name')
        )
        self.assertEqual(genera, {
            'Davallia': 'Davallia', 'Humata': 'Davallia', 'Aspidium': None,
            'Mystery': None, 'Tectaria': 'Tectaria',
        })

    def test_second_update_replaces_the_first(self):
        self.update()
        self.files[importer.NAMES_URL] = NAMES[:-1]
        self.update()
        self.assertEqual(UncheckedName.objects.count(), 5)
        self.assertEqual(
            [u.unchecked for u in DataUpdate.objects.all()], [5, 6]
        )

    def test_bad_data_keeps_the_old_data(self):
        self.update()
        problems = {
            'offline': (importer.NAMES_URL, requests.ConnectionError()),
            'too short': (importer.NAMES_URL, NAMES[:3]),
            'wrong columns': (importer.NAMES_URL, [{'a': 1}] * 20),
        }
        for problem, (url, rows) in problems.items():
            files = dict(self.files)
            self.files[url] = rows
            with self.subTest(problem), self.assertRaises(CommandError):
                self.update()
            self.files = files
        self.assertEqual(UncheckedName.objects.count(), 6)
        self.assertEqual(DataUpdate.objects.count(), 1)

    def test_only_ppg_curators_are_kept(self):
        self.update()
        self.assertEqual(
            set(CuratedTaxon.objects.values_list('curator__name', 'wfo_id')),
            {('Zoë Fern', DAVALLIA), ('Ann Moss', DAVALLIACEAE)},
        )
        self.assertEqual(Curator.objects.count(), 2)

    def test_bad_curators_keep_the_old_ones(self):
        self.update()
        self.editors = EDITORS[:1]
        with self.assertRaisesMessage(CommandError, 'Only 1 curators'):
            self.update()
        with patch('curation.importer.fetch_curators',
                   side_effect=RhakhisError('no')):
            with self.assertRaises(CommandError):
                self.update()
        self.assertEqual(Curator.objects.count(), 2)

    def test_curators_need_genera(self):
        with self.assertRaisesMessage(CommandError, 'update_names'):
            call_command('update_curators')


class CuratorIndexTests(CurationTestCase):
    def test_closest(self):
        self.update()
        genus = Genus.objects.get(name='Davallia')

        def closest():
            level = CuratorIndex().closest(genus)
            return level and (level['rank'], [str(c) for c in level['curators']])

        self.assertEqual(closest(), ('genus', ['Zoë Fern']))
        self.assertEqual(len(CuratorIndex().levels(genus)), 2)
        Curator.objects.get(name='Zoë Fern').delete()
        self.assertEqual(closest(), ('family', ['Ann Moss']))

    def test_administrators_are_not_listed(self):
        """Whether assigned a class or a phylum, even with smaller taxa too."""
        ferns = 'wfo-4100003341'
        self.files[importer.NAMES_URL] = [
            {**NAMES[0], 'parentNameUsageID': ferns},
            {**NAMES[0], 'taxonID': ferns, 'taxonRank': 'class',
             'scientificName': 'Polypodiopsida'},
            *NAMES[1:],
        ]
        for taxon_id in [ferns, 'wfo-4100004643']:
            with self.subTest(taxon_id):
                self.editors = [EDITORS[0], ('Ann Moss', ANN, {taxon_id, DAVALLIA})]
                self.update()
                self.assertTrue(
                    Curator.objects.get(orcid=ANN).is_administrator)
                level, = CuratorIndex().levels(
                    Genus.objects.get(name='Davallia'))
                self.assertEqual(
                    [str(c) for c in level['curators']], ['Zoë Fern'])
                rows = genera_of(Curator.objects.get(orcid=ANN))
                self.assertEqual([str(r['genus']) for r in rows], ['Davallia'])


class RhakhisTests(SimpleTestCase):
    def setUp(self):
        self.editors = [
            {'name': 'Zoë  Fern', 'orcid': f'https://orcid.org/{ZOE}',
             'taxaCurated': [{'acceptedName': {'wfo': DAVALLIA}}, None]},
            {'name': None, 'orcid': None, 'taxaCurated': None},
        ]
        self.answer = Mock()
        self.answer.json.side_effect = lambda: {
            'data': {'getPossibleEditors': self.editors}
        }
        session = Mock()
        session.get.side_effect = [
            Mock(text='<script src="./static/js/main.1a.js"></script>'),
            Mock(text='x={wfo_access_token:"abc123"}'),
        ]
        session.post.return_value = self.answer
        self.session = session
        patcher = patch('curation.rhakhis.requests.Session')
        patcher.start().return_value.__enter__.return_value = session
        self.addCleanup(patcher.stop)

    def test_read(self):
        self.assertEqual(
            fetch_curators(), [('Zoë Fern', ZOE, {DAVALLIA}), ('', '', set())]
        )
        self.assertNotIn('mutation', str(self.session.post.call_args))

    def test_refusal_is_not_retried(self):
        self.answer.raise_for_status.side_effect = requests.HTTPError('403')
        with self.assertRaises(RhakhisError):
            fetch_curators()
        self.assertEqual(self.session.post.call_count, 1)

    def test_unexpected_answer(self):
        self.editors = None
        with self.assertRaises(RhakhisError):
            fetch_curators()


class PageTests(CurationTestCase):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user('fern')
        self.member = Member.objects.create(
            first_name='Fern', last_name='Frond', user=self.user
        )
        self.client.force_login(self.user)

    def test_members_only(self):
        self.update()
        self.member.delete()
        for url in ['/unchecked/', '/unchecked/Davallia/', '/my-genera/']:
            self.assertEqual(self.client.get(url).status_code, 403)
        self.client.logout()
        for url in ['/unchecked/', '/unchecked/Davallia/', '/my-genera/']:
            self.assertRedirects(
                self.client.get(url), f'/accounts/login/?next={url}'
            )

    def test_before_the_first_update(self):
        self.assertContains(self.client.get('/unchecked/'), 'no data yet')

    def test_overview(self):
        self.update()
        response = self.client.get('/unchecked/')
        context = response.context
        rows = [(r['genus_name'], r['new'], r['total'])
                for r in context['accepted']]
        self.assertEqual(rows, [('Davallia', 1, 2), ('Tectaria', 0, 1)])
        self.assertContains(response, f'href="/curators/{ZOE}/"')
        self.assertEqual(
            [r['genus_name'] for r in context['other']],
            ['Aspidium', 'Humata', 'Mystery'],
        )
        self.assertEqual((context['total'], context['new']), (6, 1))
        self.assertContains(response, 'Zoë Fern')
        self.assertNotContains(response, 'Ann Moss')
        self.assertContains(response, 'No curator yet', count=1)

    def test_tables_can_be_sorted(self):
        self.update()
        for url, tables in [('/unchecked/', 2), ('/unchecked/Davallia/', 1)]:
            response = self.client.get(url)
            self.assertContains(response, 'class="sortable"', count=tables)
            self.assertContains(response, 'curation/sort.js', count=1)

    def test_tabs(self):
        self.update()
        for url in ['/unchecked/', '/unchecked/Davallia/', '/my-genera/',
                    '/curators/', f'/curators/{ZOE}/', '/leaderboard/', '/curators/apply/']:
            with self.subTest(url):
                response = self.client.get(url)
                self.assertContains(response, 'class="tabs"', count=1)
                # The menu item and the tab.
                self.assertContains(response, 'aria-current', count=2)

    def test_genera_without_unchecked_names_come_last(self):
        self.files[importer.NAMES_URL] = [
            taxon(8, 'Abacopteris', 'genus', 'accepted'), *NAMES]
        self.update()
        context = self.client.get('/unchecked/').context
        self.assertEqual(
            [(r['genus_name'], r['total']) for r in context['accepted']],
            [('Davallia', 2), ('Tectaria', 1), ('Abacopteris', 0)])

    def test_overview_uses_few_queries(self):
        self.update()
        with self.assertNumQueries(8):
            self.client.get('/unchecked/')

    def test_genus(self):
        self.update()
        response = self.client.get('/unchecked/Davallia/')
        self.assertContains(
            response, 'href="https://rhakhis-live.rbge.info/#wfo-0000000010"'
        )
        self.assertContains(
            response, '<i>Davallia</i> <i>nova</i> var. <i>alba</i>'
        )
        self.assertEqual(
            [n.is_new for n in response.context['names']], [True, False]
        )
        self.assertContains(response, '/unchecked/Humata/')
        # Everyone who can edit it, not only the closest curators.
        self.assertContains(response, 'Zoë Fern')
        self.assertContains(response, 'Ann Moss')

    def test_old_and_unknown_genus(self):
        self.update()
        self.assertContains(self.client.get('/unchecked/Humata/'), 'synonym of')
        self.assertEqual(self.client.get('/unchecked/Mystery/').status_code, 200)
        self.assertEqual(self.client.get('/unchecked/Nothing/').status_code, 404)

    def set_orcid(self, orcid):
        self.client.post('/settings/', {'save': 'details', 'orcid': orcid})
        return self.client.get('/my-genera/')

    def test_my_genera(self):
        self.update()
        self.assertContains(self.client.get('/my-genera/'), 'enter your ORCID')
        for orcid, through in [
            (ZOE, 'genus Davallia'),
            (f'https://orcid.org/{ANN}', 'family Davalliaceae'),
        ]:
            with self.subTest(through):
                response = self.set_orcid(orcid)
                row, = response.context['rows']
                self.assertEqual(
                    (str(row['genus']), row['through'], row['new'],
                     row['total'], row['older']),
                    ('Davallia', through, 1, 2, 1),
                )

    def test_home_counts(self):
        self.update()
        self.assertContains(self.client.get('/'), 'Become a curator')
        self.set_orcid(ZOE)
        context = self.client.get('/').context
        self.assertEqual((context['new'], context['total']), (1, 2))

    def test_not_a_curator(self):
        self.update()
        self.assertContains(self.set_orcid(ROSE), 'No PPG curator')


class CuratorPageTests(CurationTestCase):
    def setUp(self):
        super().setUp()
        self.update()
        self.zoe = Member.objects.create(
            first_name='Zoë', last_name='Fern', orcid=ZOE, country='Japan',
            institution='Fern <b>House</b>')
        MemberEmail.objects.create(member=self.zoe, email='zoe+x@example.org')
        self.client.force_login(get_user_model().objects.create_user('kim'))
        Member.objects.create(
            first_name='Kim', last_name='Moss',
            user=get_user_model().objects.get(username='kim'))

    def test_members_only(self):
        Member.objects.filter(first_name='Kim').delete()
        for url in ['/curators/', f'/curators/{ZOE}/']:
            response = self.client.get(url)
            self.assertNotContains(response, 'zoe+x', status_code=403)
        self.client.logout()
        for url in ['/curators/', f'/curators/{ZOE}/']:
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_list(self):
        response = self.client.get('/curators/')
        ann, zoe = response.context['rows']
        self.assertEqual(ann['taxa'], [{'name': 'Davalliaceae', 'rank': 'family'}])
        self.assertEqual(ann['address'], '')
        self.assertEqual(zoe['address'], 'zoe+x@example.org')
        # Davallia has a curator of its own, so it does not lead to Ann.
        self.assertEqual(ann['search'], 'Davalliaceae')
        self.assertEqual(zoe['search'], 'Davallia Davalliaceae')
        self.assertContains(response, 'type="checkbox"', count=1)
        self.assertContains(response, 'Fern &lt;b&gt;House')

    def test_family_curator_is_found_by_genera_without_their_own(self):
        Curator.objects.get(orcid=ZOE).delete()
        row, = self.client.get('/curators/').context['rows']
        self.assertEqual(row['search'], 'Davallia Davalliaceae')

    def test_contact_page(self):
        response = self.client.get(f'/curators/{ZOE}/')
        self.assertContains(response, 'href="mailto:zoe%2Bx@example.org"')
        self.assertContains(response, 'Japan')
        response = self.client.get(f'/curators/{ANN}/')
        self.assertContains(response, 'no email address')
        self.assertContains(response, '/unchecked/Davallia/')

    def test_inactive_members_cannot_be_contacted(self):
        self.zoe.is_active = False
        self.zoe.save()
        for url in ['/curators/', f'/curators/{ZOE}/']:
            self.assertNotContains(self.client.get(url), 'zoe+x')

    def test_hidden_email(self):
        self.zoe.hide_email = True
        self.zoe.save()
        for url in ['/curators/', f'/curators/{ZOE}/']:
            response = self.client.get(url)
            self.assertNotContains(response, 'example.org')
            self.assertContains(response, 'Fern &lt;b&gt;House')
        self.assertContains(response, 'chosen not to show')
        response = self.client.get('/curators/')
        self.assertContains(response, 'Email hidden')
        self.assertNotContains(response, 'type="checkbox"')

    def test_administrators_and_unknown_people_have_no_page(self):
        Curator.objects.filter(orcid=ANN).update(is_administrator=True)
        self.assertNotContains(self.client.get('/curators/'), 'Ann Moss')
        for orcid in [ANN, ROSE]:
            self.assertEqual(
                self.client.get(f'/curators/{orcid}/').status_code, 404)

    def test_list_uses_few_queries(self):
        with self.assertNumQueries(10):
            self.client.get('/curators/')
