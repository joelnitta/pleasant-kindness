from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import requests
from django.contrib.auth import get_user_model
from django.core import mail
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from .importer import build_plan
from .models import Member, MemberEmail

ORCID = '0000-0002-1825-0097'
OTHER_ORCID = '0000-0001-5109-3700'
KEYS = {
    'ORCID_CLIENT_ID': 'orcid-id', 'ORCID_CLIENT_SECRET': 'orcid-secret',
    'GITHUB_CLIENT_ID': 'github-id', 'GITHUB_CLIENT_SECRET': 'github-secret',
}


def answer(data, status=200):
    response = Mock(status_code=status)
    response.json.return_value = data
    if status >= 400:
        response.raise_for_status.side_effect = requests.HTTPError(
            f'{status} secret-token')
    return response


class ConnectTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user('fern', 'fern@example.org', 'x')
        self.member = Member.objects.create(
            first_name='Fern', last_name='Frond', user=self.user)
        MemberEmail.objects.create(member=self.member, email='fern@example.org')
        self.other = Member.objects.create(
            first_name='Moss', last_name='Green',
            user=User.objects.create_user('moss', 'moss@example.org', 'x'))
        self.client.force_login(self.user)
        self.url = reverse('settings')
        # No test may ask the real sites.
        for name, value in [
            ('post', answer({'access_token': 'secret-token', 'orcid': ORCID})),
            ('get', answer({'login': 'Fern-Frond'})),
        ]:
            patcher = patch(f'members.connect.requests.{name}', return_value=value)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        patcher = patch.dict('os.environ', KEYS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def start(self, slug='orcid'):
        response = self.client.post(f'/settings/connect/{slug}/')
        self.assertEqual(response.status_code, 302)
        return response.url, {
            key: value for key, (value,) in
            parse_qs(urlsplit(response.url).query).items()
        }

    def come_back(self, slug='orcid', **query):
        return self.client.get(
            f'/settings/connect/{slug}/callback/', query, follow=True)

    def connect(self, slug='orcid'):
        _, query = self.start(slug)
        response = self.come_back(slug, code='abc', state=query['state'])
        self.member.refresh_from_db()
        return response

    def test_connect_orcid(self):
        url, query = self.start()
        self.assertTrue(url.startswith('https://orcid.org/oauth/authorize?'))
        self.assertEqual(
            (query['client_id'], query['scope'], query['redirect_uri']),
            ('orcid-id', '/authenticate',
             'http://testserver/settings/connect/orcid/callback/'))
        self.assertNotIn('secret', url)
        response = self.come_back(code='abc', state=query['state'])
        self.assertContains(response, 'is now verified')
        self.assertContains(response, 'Disconnect ORCID')
        sent = self.post.call_args.kwargs['data']
        self.assertEqual(
            (sent['code'], sent['client_secret'], sent['redirect_uri']),
            ('abc', 'orcid-secret', query['redirect_uri']))
        self.member.refresh_from_db()
        self.assertEqual(self.member.orcid, ORCID)
        self.assertTrue(self.member.orcid_is_verified)
        self.assertNotIn('secret-token', str(dict(self.client.session)))

    def test_connect_github(self):
        url, query = self.start('github')
        self.assertTrue(
            url.startswith('https://github.com/login/oauth/authorize?'))
        self.assertNotIn('scope', query)
        self.come_back('github', code='abc', state=query['state'])
        self.member.refresh_from_db()
        self.assertEqual(self.member.github_username, 'Fern-Frond')
        self.assertTrue(self.member.has_verified('github_username'))
        self.assertFalse(self.member.orcid_is_verified)

    def test_only_an_attempt_from_this_session_counts(self):
        self.come_back(code='abc', state='')
        self.come_back(code='abc')
        _, query = self.start()
        for slug, state in [('orcid', 'wrong'), ('github', query['state'])]:
            with self.subTest(slug):
                _, query = self.start()
                state = query['state'] if slug == 'github' else state
                response = self.come_back(slug, code='abc', state=state)
                self.assertContains(response, 'expired')
        # An address that was used once does not work again.
        self.post.assert_not_called()
        _, query = self.start()
        for _ in range(2):
            self.come_back(code='abc', state=query['state'])
        self.post.assert_called_once()

    def test_problems_change_nothing(self):
        _, query = self.start()
        response = self.come_back(error='access_denied', state=query['state'])
        self.assertContains(response, 'You did not connect ORCID')
        problems = [
            ('orcid', 'post', answer({}, 500)),
            ('orcid', 'post', answer({'error': 'invalid_grant'})),
            ('orcid', 'post', answer({'orcid': '0000-0002-1825-0098'})),
            ('orcid', 'post', answer({'orcid': None})),
            ('orcid', 'post', answer(['x'])),
            ('github', 'get', answer({}, 401)),
            ('github', 'get', answer({'login': 'not valid'})),
        ]
        for slug, method, value in problems:
            with self.subTest(slug=slug, answer=value.json()), \
                    patch(f'members.connect.requests.{method}',
                          return_value=value), \
                    self.assertLogs('members.connect', 'WARNING') as logs:
                response = self.connect(slug)
                self.assertContains(response, 'did not confirm who you are')
                self.assertNotIn('secret-token', str(logs.output))
        with patch('members.connect.requests.post',
                   side_effect=requests.Timeout), \
                self.assertLogs('members.connect', 'WARNING'):
            self.connect()
        self.assertEqual(
            (self.member.orcid, self.member.github_username), ('', ''))

    def test_verified_ids_win_over_others(self):
        get_user_model().objects.create_superuser('boss', 'boss@example.org')
        self.other.orcid = ORCID
        self.other.save()
        self.connect()
        self.other.refresh_from_db()
        self.assertEqual((self.other.orcid, self.member.orcid), ('', ORCID))
        message, = mail.outbox
        self.assertEqual(message.to, ['boss@example.org'])
        for text in ['Fern Frond', 'Moss Green', ORCID,
                     f'/admin/members/member/{self.other.pk}/change/']:
            self.assertIn(text, message.body)

        # Nobody can take it back.
        self.client.force_login(self.other.user)
        self.assertContains(self.connect(), 'already connected')
        self.other.refresh_from_db()
        self.member.refresh_from_db()
        self.assertEqual((self.other.orcid, self.member.orcid), ('', ORCID))
        self.assertTrue(self.member.orcid_is_verified)

    def test_github_names_ignore_case(self):
        self.other.github_username = 'fern-frond'
        self.other.save()
        self.connect('github')
        self.other.refresh_from_db()
        self.assertEqual(self.other.github_username, '')

    def import_orcid(self):
        return build_plan('first_name,last_name,email,orcid\n'
                          f'Fern,Frond,fern@example.org,{OTHER_ORCID}\n')

    def test_disconnect_removes_the_id(self):
        self.connect()
        plan = self.import_orcid()
        self.assertEqual((len(plan.kept), plan.changed), (1, []))

        response = self.client.post('/settings/disconnect/orcid/', follow=True)
        self.assertContains(response, 'has been removed')
        self.assertNotContains(response, ORCID)
        self.member.refresh_from_db()
        self.assertEqual((self.member.orcid, self.member.verified_orcid), ('', ''))
        # An import does not put one back.
        self.assertEqual(self.import_orcid().changed, [])
        self.assertContains(self.connect(), 'is now verified')

    def test_unverified_ids_can_be_connected_or_removed(self):
        """They come from imports, staff, or before typing them was removed."""
        for action in ['connect', 'remove']:
            with self.subTest(action):
                self.client.post('/settings/disconnect/orcid/')
                Member.objects.filter(pk=self.member.pk).update(orcid=OTHER_ORCID)
                page = self.client.get(self.url)
                self.assertContains(page, 'Not verified')
                self.assertContains(page, 'Connect ORCID')
                self.assertContains(page, 'Remove ORCID iD')
                if action == 'connect':
                    self.connect()
                else:
                    self.client.post('/settings/disconnect/orcid/')
                self.member.refresh_from_db()
                self.assertEqual(
                    self.member.orcid, ORCID if action == 'connect' else '')

    def test_changes_by_staff_end_the_verification(self):
        self.connect()
        self.member.orcid = OTHER_ORCID
        self.member.save()
        self.assertFalse(self.member.orcid_is_verified)
        # Its real owner can still connect the old one.
        self.client.force_login(self.other.user)
        self.assertContains(self.connect(), 'is now verified')

    def test_database_allows_one_verified_owner(self):
        self.connect()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Member.objects.filter(pk=self.other.pk).update(verified_orcid=ORCID)

    def test_no_button_without_keys(self):
        with patch.dict('os.environ', {'ORCID_CLIENT_SECRET': ''}):
            response = self.client.get(self.url)
            self.assertNotContains(response, 'Connect ORCID')
            self.assertContains(response, "ORCID can't be connected")
            self.assertContains(response, 'Connect GitHub')
            self.assertEqual(
                self.client.post('/settings/connect/orcid/').status_code, 404)
        self.assertEqual(
            self.client.post('/settings/connect/gitlab/').status_code, 404)

    def test_members_only_and_never_a_login(self):
        self.assertEqual(
            self.client.get('/settings/connect/orcid/').status_code, 405)
        self.client.logout()
        for path in ['connect/orcid/', 'disconnect/orcid/']:
            response = self.client.post(f'/settings/{path}')
            self.assertIn('/accounts/login/', response.url)
        response = self.client.get(
            '/settings/connect/orcid/callback/?code=abc&state=x')
        self.assertIn('/accounts/login/', response.url)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.post.assert_not_called()
