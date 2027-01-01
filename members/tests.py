import re
from unittest.mock import Mock, patch

import requests
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .importer import apply_plan, build_plan
from .models import Member, MemberEmail

HEADER = 'first_name,last_name,institution,country,email,orcid,other_emails\n'


def run(rows):
    plan = build_plan(HEADER + rows)
    apply_plan(plan)
    return plan


class ImporterTests(TestCase):
    def test_adds_members_with_several_emails(self):
        plan = run(
            'Fern,Frond,Kew,UK,Fern@Example.org,'
            'https://orcid.org/0000-0002-1825-0097,f2@example.org; F3@example.org\n'
            ',,,,,,\n'
        )
        self.assertEqual((len(plan.added), plan.blank_rows), (1, 1))
        member = Member.objects.get()
        self.assertEqual(member.orcid, '0000-0002-1825-0097')
        self.assertEqual(
            [e.email for e in member.emails.all()],
            ['f2@example.org', 'f3@example.org', 'fern@example.org'],
        )

    def test_reads_excel_style_file(self):
        plan = build_plan(
            '\ufefffirst_name,last_name,email\r\nFern,Frond,f@example.org\r\n'
        )
        self.assertEqual((plan.errors, len(plan.added)), ([], 1))

    def test_same_file_twice_changes_nothing(self):
        row = 'Fern,Frond,Kew,UK,f@example.org,,\n'
        run(row)
        plan = build_plan(HEADER + row)
        self.assertEqual(plan.unchanged, 1)
        self.assertFalse(plan.can_apply)

    def test_updates_by_any_email_and_keeps_existing_data(self):
        run('Fern,Frond,Kew,UK,f@example.org,,old@example.org\n')
        plan = run('Fern,Frond,,Japan,new@example.org,,old@example.org\n')
        self.assertEqual(len(plan.changed), 1)
        member = Member.objects.get()
        self.assertEqual((member.institution, member.country), ('Kew', 'Japan'))
        self.assertEqual(member.emails.count(), 3)

    def test_preview_saves_nothing(self):
        build_plan(HEADER + 'Fern,Frond,,,f@example.org,,\n')
        self.assertFalse(Member.objects.exists())

    def test_reports_members_missing_from_file(self):
        run('Fern,Frond,,,f@example.org,,\n')
        plan = run('Moss,Green,,,m@example.org,,\n')
        self.assertEqual([str(m) for m in plan.not_in_file], ['Fern Frond'])
        self.assertTrue(Member.objects.get(last_name='Frond').is_active)

    def test_warns_about_repeated_names(self):
        run('Fern,Frond,,,f@example.org,,\n')
        plan = build_plan(
            HEADER + 'fern,FROND,,,x@example.org,,\n'
            'Moss,Green,,,a@example.org,,\nMoss,Green,,,b@example.org,,\n'
        )
        self.assertEqual(len(plan.warnings), 2)
        self.assertTrue(plan.can_apply)

    def test_problems_block_the_whole_import(self):
        run('A,One,,,a@example.org,,\nB,Two,,,b@example.org,,\n')
        bad_rows = {
            'missing name': ',Frond,,,f@example.org,,\n',
            'missing email': 'Fern,Frond,,,,,\n',
            'invalid email': 'Fern,Frond,,,not-an-email,,\n',
            'repeated email': 'C,C,,,c@example.org,,\nD,D,,,C@example.org,,\n',
            'two members': 'A,One,,,a@example.org,,b@example.org\n',
            'bad orcid': 'Fern,Frond,,,f@example.org,1234,\n',
            'extra cells': 'Fern,Frond,,,f@example.org,,,,surplus\n',
        }
        for name, rows in bad_rows.items():
            with self.subTest(name):
                plan = build_plan(HEADER + 'Ok,Ok,,,ok@example.org,,\n' + rows)
                self.assertTrue(plan.errors)
                self.assertFalse(plan.can_apply)
                with self.assertRaises(ValueError):
                    apply_plan(plan)
        self.assertEqual(Member.objects.count(), 2)

    def test_missing_columns_and_empty_file(self):
        self.assertTrue(build_plan('name,email\nx,y\n').errors)
        self.assertTrue(build_plan('').errors)


class ImportPageTests(TestCase):
    url = '/staff/members/import/'

    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user('staff', is_staff=True)
        self.manager = User.objects.create_user('manager', is_staff=True)
        self.manager.user_permissions.set(Permission.objects.filter(
            codename__in=['add_member', 'change_member']
        ))

    def upload(self, content):
        return self.client.post(
            self.url, {'file': SimpleUploadedFile('members.csv', content)}
        )

    def test_requires_permission(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.post(self.url, {
            'confirm': '1', 'csv_text': HEADER + 'F,F,,,f@example.org,,\n'
        })
        self.assertFalse(Member.objects.exists())

    def test_preview_then_confirm(self):
        self.client.force_login(self.manager)
        text = HEADER + 'Fern,<b>Frond</b>,,,f@example.org,,\n'
        response = self.upload(text.encode())
        self.assertContains(response, '1 to add')
        self.assertNotContains(response, '<b>Frond')
        self.assertFalse(Member.objects.exists())

        response = self.client.post(
            self.url,
            {'confirm': '1', 'csv_text': response.context['csv_text']},
            follow=True,
        )
        self.assertContains(response, '1 added')
        self.assertEqual(MemberEmail.objects.get().email, 'f@example.org')

    def test_rejects_wrong_encoding(self):
        self.client.force_login(self.manager)
        self.assertContains(
            self.upload('first_name\nJosé'.encode('latin-1')), 'not UTF-8'
        )

    def test_greeting_leaves_out_initials(self):
        for first_name, greeting in [
            ('Fern', 'Fern'), ('Fern H.', 'Fern'), ('Fern H', 'Fern'),
            ('R. Fern', 'Fern'), ('Fern A.B.', 'Fern'),
            ('Zoë É.', 'Zoë'), ('Li-Fern', 'Li-Fern'),
            ('Rosa Fern', 'Rosa Fern'), ('Bo', 'Bo'), ('F. H.', 'F. H.'),
        ]:
            with self.subTest(first_name):
                self.assertEqual(
                    Member(first_name=first_name).greeting_name, greeting)

    def test_admin_pages_load(self):
        admin = get_user_model().objects.create_superuser('admin2')
        self.client.force_login(admin)
        member = Member.objects.create(first_name='Fern', last_name='Frond')
        MemberEmail.objects.create(member=member, email='f@example.org')
        for url in [
            reverse('admin:members_member_changelist') + '?q=f@example.org',
            reverse('admin:members_member_change', args=[member.pk]),
            reverse('staff_dashboard'),
        ]:
            with self.subTest(url):
                self.assertEqual(self.client.get(url).status_code, 200)


class SettingsTests(TestCase):
    PASSWORD = 'a-long-test-passphrase'

    def setUp(self):
        cache.clear()  # allauth's rate limits are kept in the cache
        self.user = get_user_model().objects.create_user(
            'fern', 'old@example.org', self.PASSWORD)
        EmailAddress.objects.create(
            user=self.user, email='old@example.org', verified=True, primary=True)
        self.member = Member.objects.create(
            first_name='Fern', last_name='Frond', user=self.user)
        MemberEmail.objects.create(member=self.member, email='old@example.org')
        self.other = Member.objects.create(
            first_name='Moss', last_name='Green', orcid='0000-0001-5109-3700')
        MemberEmail.objects.create(member=self.other, email='moss@example.org')
        self.client.force_login(self.user)
        self.url = reverse('settings')
        # No test may ask the real GitHub.
        patcher = patch('members.github.requests.get')
        self.github = patcher.start()
        self.addCleanup(patcher.stop)
        self.github_answers(200, login='Fern-Frond', type='User')

    def github_answers(self, status, **data):
        response = Mock(status_code=status)
        response.json.return_value = data
        if status >= 400:
            response.raise_for_status.side_effect = requests.HTTPError(status)
        self.github.side_effect = None
        self.github.return_value = response

    def save_details(self, **data):
        return self.client.post(self.url, {'save': 'details', **data})

    def change_email(self, email, password=PASSWORD):
        return self.client.post(
            self.url, {'save': 'email', 'email': email, 'password': password},
            follow=True)

    def confirm(self, message):
        path = re.search(
            r'https?://[^/\s]+(/\S*confirm-email/\S+)', message.body).group(1)
        return self.client.post(path)

    def addresses(self):
        self.user.refresh_from_db()
        return self.user.email, list(
            EmailAddress.objects.filter(user=self.user, verified=True)
            .values_list('email', flat=True))

    def test_members_only(self):
        self.member.delete()
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_privacy(self):
        def save(**data):
            self.client.post(self.url, {'save': 'privacy', **data})
            self.member.refresh_from_db()
            return self.member.hide_email, self.member.hide_from_leaderboard

        self.assertEqual(save(hide_email='on'), (True, False))
        self.assertContains(self.client.get(self.url), ' checked', count=1)
        # Saving the details leaves the privacy settings alone.
        self.save_details(country='Japan')
        self.member.refresh_from_db()
        self.assertTrue(self.member.hide_email)
        self.assertEqual(save(hide_from_leaderboard='on'), (False, True))
        self.assertEqual(self.member.country, 'Japan')

    def test_details(self):
        response = self.save_details(
            orcid='https://orcid.org/0000-0002-1825-0097', institution='Kew',
            other_institutions=' Herbarium A, Room 1 \r\n\r\nGarden B',
            country='UK')
        self.assertRedirects(response, self.url)
        self.member.refresh_from_db()
        self.assertEqual(
            (self.member.orcid, self.member.institution,
             self.member.other_institutions, self.member.country),
            ('0000-0002-1825-0097', 'Kew', 'Herbarium A, Room 1\nGarden B', 'UK'))
        self.assertIsNotNone(self.member.details_edited_at)
        self.save_details(orcid='')
        self.member.refresh_from_db()
        self.assertEqual(self.member.orcid, '')

    def test_orcid_must_be_valid_and_unused(self):
        for orcid in ['0000-0002-1825-0098', 'nonsense', self.other.orcid]:
            with self.subTest(orcid):
                response = self.save_details(orcid=orcid)
                self.assertTrue(response.context['details_form'].errors)
        self.member.refresh_from_db()
        self.assertEqual(self.member.orcid, '')

    def test_github_username(self):
        for value in ['Fern-Frond', '@Fern-Frond', 'github.com/Fern-Frond',
                      'https://github.com/Fern-Frond/']:
            with self.subTest(value):
                self.save_details(github_username='')
                self.save_details(github_username=value)
                self.member.refresh_from_db()
                self.assertEqual(self.member.github_username, 'Fern-Frond')
        self.other.github_username = 'moss'
        self.other.save()
        self.github.reset_mock()
        for value in ['MOSS', 'two words', 'fern@example.org', 'a--b', '-a',
                      'github.com/pteridogroup/ppg', 'a' * 40]:
            with self.subTest(value):
                response = self.save_details(github_username=value)
                self.assertIn(
                    'github_username', response.context['details_form'].errors)
        self.github.assert_not_called()
        self.member.refresh_from_db()
        self.assertEqual(self.member.github_username, 'Fern-Frond')

    def test_github_username_must_exist(self):
        for status, data in [
            (404, {}), (200, {'login': 'kew', 'type': 'Organization'}),
        ]:
            with self.subTest(status):
                self.github_answers(status, **data)
                response = self.save_details(github_username='fern-frond')
                self.assertContains(response, 'no personal account')
        # Saved as GitHub writes it, and not checked again if it stays the same.
        self.github_answers(200, login='Fern-Frond', type='User')
        self.save_details(github_username='fern-frond')
        self.github.reset_mock()
        self.save_details(github_username='Fern-Frond', country='UK')
        self.github.assert_not_called()
        self.member.refresh_from_db()
        self.assertEqual(
            (self.member.github_username, self.member.country),
            ('Fern-Frond', 'UK'))

    def test_github_problems_do_not_block_saving(self):
        for number, problem in enumerate(['timeout', 403, 500]):
            with self.subTest(problem), \
                    self.assertLogs('members.forms', 'WARNING'):
                if problem == 'timeout':
                    self.github.side_effect = requests.Timeout
                else:
                    self.github_answers(problem)
                response = self.client.post(
                    self.url, {'save': 'details',
                               'github_username': f'fern-{number}'}, follow=True)
                self.assertContains(response, 'could not check')
                self.member.refresh_from_db()
                self.assertEqual(self.member.github_username, f'fern-{number}')

    def test_import_keeps_what_members_edited(self):
        self.save_details(institution='Kew', country='UK')
        plan = run('Fern,Frond,Old Place,Japan,old@example.org,,\n'
                   'Moss,Green,New Place,,moss@example.org,,\n')
        self.assertEqual(len(plan.kept), 2)
        self.member.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual(
            (self.member.institution, self.member.country), ('Kew', 'UK'))
        self.assertEqual(self.other.institution, 'New Place')

    def test_change_email(self):
        self.assertContains(self.client.get(self.url), 'ourppg')
        response = self.change_email('New@Example.org')
        self.assertContains(response, 'Waiting for you to confirm')
        message, = mail.outbox
        self.assertEqual(message.to, ['new@example.org'])
        # Nothing changes until the link is opened.
        self.assertEqual(
            self.addresses(), ('old@example.org', ['old@example.org']))

        self.confirm(message)
        self.assertEqual(
            self.addresses(), ('new@example.org', ['new@example.org']))
        notice, = mail.outbox[1:]
        self.assertEqual(notice.to, ['old@example.org'])
        self.assertIn('to new@example.org', notice.body)
        self.assertNotIn('IP address', notice.body)
        self.assertEqual(
            [e.email for e in self.member.emails.all()],
            ['new@example.org', 'old@example.org'])
        self.member.refresh_from_db()
        self.assertEqual(self.member.user, self.user)

        self.client.logout()
        for email, works in [('old@example.org', False), ('new@example.org', True)]:
            self.client.post(
                reverse('account_login'),
                {'login': email, 'password': self.PASSWORD})
            self.assertEqual('_auth_user_id' in self.client.session, works)

    def test_staff_are_told_about_a_new_address(self):
        User = get_user_model()
        User.objects.create_superuser('boss', 'boss@example.org')
        User.objects.create_user('helper', 'helper@example.org', is_staff=True)
        self.change_email('new@example.org')
        self.assertEqual(len(mail.outbox), 1)  # Only the link, so far.
        self.confirm(mail.outbox[0])
        message, = [m for m in mail.outbox if 'boss@example.org' in m.to]
        self.assertEqual(message.to, ['boss@example.org'])
        for text in ['Fern Frond', 'Old: old@example.org',
                     'New: new@example.org', 'ourppg',
                     f'/admin/members/member/{self.member.pk}/change/']:
            self.assertIn(text, message.body)
        self.assertNotIn('helper@example.org', str([m.to for m in mail.outbox]))

    def test_failed_notice_does_not_stop_the_change(self):
        get_user_model().objects.create_superuser('boss', 'boss@example.org')
        self.change_email('new@example.org')
        with patch('members.notify.send_mail', side_effect=OSError), \
                self.assertLogs('members.notify', 'ERROR'):
            self.confirm(mail.outbox[0])
        self.assertEqual(self.addresses()[0], 'new@example.org')

    def test_email_must_be_free_and_needs_the_password(self):
        for email, password in [
            ('moss@example.org', self.PASSWORD),
            ('old@example.org', self.PASSWORD),
            ('not an address', self.PASSWORD),
            ('new@example.org', 'wrong'),
            ('new@example.org', ''),
        ]:
            with self.subTest(email=email, password=password):
                response = self.change_email(email, password)
                self.assertTrue(response.context['email_form'].errors)
        self.assertEqual(mail.outbox, [])

    def test_cancelled_or_replaced_links_do_not_work(self):
        self.change_email('typo@example.org')
        self.change_email('new@example.org')
        self.client.post(self.url, {'save': 'cancel'})
        self.assertNotContains(self.client.get(self.url), 'Waiting for you')
        for message in list(mail.outbox):
            self.confirm(message)
        self.assertEqual(
            self.addresses(), ('old@example.org', ['old@example.org']))

    def test_repeated_requests(self):
        self.change_email('new@example.org')
        response = self.change_email('new@example.org')
        self.assertContains(response, 'wait a few')
        self.assertEqual(len(mail.outbox), 1)
        self.confirm(mail.outbox[0])
        self.assertEqual(self.addresses()[0], 'new@example.org')

    def test_password_guesses_are_limited(self):
        codes = [self.change_email('new@example.org', 'wrong').status_code
                 for _ in range(11)]
        self.assertEqual(codes[-1], 429)

    def test_default_email_page_leads_here(self):
        self.assertRedirects(self.client.get('/accounts/email/'), self.url)
