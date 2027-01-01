import csv
import io
from datetime import timedelta
from io import StringIO
from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from members.models import Member

from . import importer
from .models import Curator, DataUpdate, Genus, UncheckedName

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
CURATORS = [
    {'name': 'Zoë  Fern ', 'orcid': '0000-0002-1825-0097',
     'email': 'private@example.org'},
    {'name': 'Ann Moss', 'orcid': 'https://orcid.org/0000-0001-5109-3700',
     'email': ''},
]
GENERA = [
    {'genus': 'Davallia', 'curator_1': 'Zoë Fern', 'curator_2': '',
     'curator_6': 'Ann Moss'},
    {'genus': 'Tectaria', 'curator_1': '', 'curator_2': 'NA',
     'curator_6': ''},
    {'genus': 'Not in PPG', 'curator_1': 'Ann Moss', 'curator_2': '',
     'curator_6': ''},
]


class CurationTestCase(TestCase):
    def setUp(self):
        self.files = {
            importer.NAMES_URL: NAMES,
            importer.SHEET_URL + 'curators': CURATORS,
            importer.SHEET_URL + 'genera': GENERA,
        }
        for patcher in [
            patch('curation.importer.requests.get', self.get),
            patch('curation.importer.MIN_NAMES', 5),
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


class ImporterTests(CurationTestCase):
    def test_update(self):
        self.update()
        self.assertEqual(UncheckedName.objects.count(), 6)
        davallia = Genus.objects.get(name='Davallia')
        self.assertEqual(davallia.family, 'Davalliaceae')
        self.assertEqual(
            [str(c) for c in davallia.curators.all()], ['Ann Moss', 'Zoë Fern']
        )
        self.assertEqual(
            set(Curator.objects.values_list('orcid', flat=True)),
            {'0000-0002-1825-0097', '0000-0001-5109-3700'},
        )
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
            'sheet is private':
                (importer.SHEET_URL + 'genera', [{'<html>': 1}]),
            'no curators': (importer.SHEET_URL + 'genera', GENERA[1:2]),
        }
        for problem, (url, rows) in problems.items():
            files = dict(self.files)
            self.files[url] = rows
            with self.subTest(problem), self.assertRaises(CommandError):
                self.update()
            self.files = files
        self.assertEqual(UncheckedName.objects.count(), 6)
        self.assertEqual(DataUpdate.objects.count(), 1)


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
        for url in ['/unchecked/', '/unchecked/Davallia/']:
            self.assertEqual(self.client.get(url).status_code, 403)
        self.client.logout()
        for url in ['/unchecked/', '/unchecked/Davallia/']:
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
        self.assertEqual(
            [r['genus_name'] for r in context['other']],
            ['Aspidium', 'Humata', 'Mystery'],
        )
        self.assertEqual((context['total'], context['new']), (6, 1))
        self.assertContains(response, 'Ann Moss, Zoë Fern')
        self.assertContains(response, 'No curator yet', count=1)
        self.assertNotContains(response, 'example.org')

    def test_tables_can_be_sorted(self):
        self.update()
        for url, tables in [('/unchecked/', 2), ('/unchecked/Davallia/', 1)]:
            response = self.client.get(url)
            self.assertContains(response, 'class="sortable"', count=tables)
            self.assertContains(response, 'curation/sort.js', count=1)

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

    def test_old_and_unknown_genus(self):
        self.update()
        self.assertContains(self.client.get('/unchecked/Humata/'), 'synonym of')
        self.assertEqual(self.client.get('/unchecked/Mystery/').status_code, 200)
        self.assertEqual(self.client.get('/unchecked/Nothing/').status_code, 404)
