import json
import os
import re
import subprocess
import sys

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from members.models import Member, MemberEmail

PASSWORD = 'a-long-test-passphrase'


class ProductionSettingsTests(SimpleTestCase):
    """Load settings in a fresh process, since they are read at import time."""

    def load(self, **env):
        names = [
            'DEBUG', 'ALLOWED_HOSTS', 'SECURE_SSL_REDIRECT',
            'SESSION_COOKIE_SECURE', 'CSRF_TRUSTED_ORIGINS',
            'EMAIL_BACKEND', 'DEFAULT_FROM_EMAIL',
        ]
        code = (
            'import json; from myproject import settings as s; '
            f'print(json.dumps({{n: getattr(s, n, None) for n in {names}}}))'
        )
        return subprocess.run(
            [sys.executable, '-c', code],
            cwd=settings.BASE_DIR,
            env={'PATH': os.environ.get('PATH', ''), **env},
            capture_output=True,
            text=True,
        )

    def test_refuses_to_start_without_secret_key(self):
        result = self.load()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('SECRET_KEY', result.stderr)

    def test_refuses_the_old_public_key(self):
        result = self.load(
            SECRET_KEY='django-insecure-dev-key-change-in-production'
        )
        self.assertNotEqual(result.returncode, 0)

    def test_defaults_are_production_safe(self):
        result = self.load(
            SECRET_KEY='x' * 50, RAILWAY_PUBLIC_DOMAIN='ppg.up.railway.app'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        values = json.loads(result.stdout)
        self.assertFalse(values['DEBUG'])
        self.assertTrue(values['SECURE_SSL_REDIRECT'])
        self.assertTrue(values['SESSION_COOKIE_SECURE'])
        self.assertEqual(
            values['ALLOWED_HOSTS'],
            ['ppg.up.railway.app', 'healthcheck.railway.app'],
        )
        self.assertEqual(
            values['CSRF_TRUSTED_ORIGINS'], ['https://ppg.up.railway.app']
        )

    def test_email_uses_resend_when_configured(self):
        sender = 'PPG <noreply@ppg.example.org>'
        result = self.load(
            SECRET_KEY='x' * 50,
            RESEND_API_KEY='test-key',
            DEFAULT_FROM_EMAIL=sender,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        values = json.loads(result.stdout)
        self.assertEqual(
            values['EMAIL_BACKEND'], 'anymail.backends.resend.EmailBackend'
        )
        self.assertEqual(values['DEFAULT_FROM_EMAIL'], sender)

    def test_resend_requires_a_sender_address(self):
        result = self.load(SECRET_KEY='x' * 50, RESEND_API_KEY='test-key')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('DEFAULT_FROM_EMAIL', result.stderr)


class PageAccessTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user('member', password=PASSWORD)
        self.staff = User.objects.create_user(
            'staff', password=PASSWORD, is_staff=True
        )

    def test_public_pages(self):
        for name in ['index', 'about', 'health_check', 'account_login',
                     'account_signup', 'account_reset_password']:
            with self.subTest(name):
                self.assertEqual(
                    self.client.get(reverse(name)).status_code, 200
                )

    def test_home_depends_on_the_visitor(self):
        url = reverse('index')
        self.assertContains(self.client.get(url), 'Create an account')
        self.client.force_login(self.user)
        self.assertContains(self.client.get(url), 'not linked to an active')

        member = Member.objects.create(
            first_name='Fern', last_name='Frond', user=self.user
        )
        response = self.client.get(url)
        self.assertContains(response, 'Welcome, Fern')
        self.assertContains(response, 'Fern Frond')
        self.assertContains(response, 'aria-current', count=1)
        self.assertNotContains(response, reverse('staff_dashboard'))

        member.is_active = False
        member.save()
        self.assertContains(self.client.get(url), 'not linked to an active')

    def test_old_members_page_leads_home(self):
        self.assertRedirects(self.client.get(reverse('members')), '/')

    def test_change_password(self):
        self.client.force_login(self.user)
        url = reverse('account_change_password')
        self.assertContains(self.client.get(url), 'PPG Members Portal')
        new = 'another-long-passphrase'
        response = self.client.post(url, {
            'oldpassword': PASSWORD, 'password1': new, 'password2': new,
        })
        self.assertRedirects(response, '/')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new))

    def test_admin_logout_works(self):
        self.client.force_login(self.staff)
        response = self.client.post(reverse('admin:logout'))
        self.assertRedirects(response, reverse('index'))

    def test_staff_page_requires_staff(self):
        url = reverse('staff_dashboard')
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_unknown_page_uses_site_styling(self):
        response = self.client.get('/no-such-page/')
        self.assertContains(response, 'PPG Members Portal', status_code=404)


class SignupTests(TestCase):
    def setUp(self):
        cache.clear()  # allauth's rate limits are kept in the cache
        self.member = Member.objects.create(
            first_name='Fern', last_name='Frond'
        )
        for email in ['fern@example.org', 'frond@example.org']:
            MemberEmail.objects.create(member=self.member, email=email)

    def sign_up(self, email):
        return self.client.post(reverse('account_signup'), {
            'email': email, 'password1': PASSWORD, 'password2': PASSWORD,
        })

    def log_in(self, email):
        self.client.post(
            reverse('account_login'), {'login': email, 'password': PASSWORD}
        )
        return '_auth_user_id' in self.client.session

    def confirm_latest_email(self):
        path = re.search(
            r'https?://[^/\s]+(/\S*confirm-email/\S+)', mail.outbox[-1].body
        ).group(1)
        self.client.post(path)

    def test_unlisted_email_is_rejected(self):
        response = self.sign_up('stranger@example.org')
        self.assertContains(response, 'not listed in the approved member')
        self.assertFalse(get_user_model().objects.exists())

    def test_inactive_member_is_rejected(self):
        self.member.is_active = False
        self.member.save()
        self.sign_up('fern@example.org')
        self.assertFalse(get_user_model().objects.exists())

    def test_member_is_linked_only_after_verifying(self):
        self.sign_up('Fern@Example.org')
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertTrue(message.subject.startswith('[PPG Members Portal]'))
        self.assertIn('Pteridophyte Phylogeny Group', message.body)
        self.assertNotIn('example.com', message.body)
        self.assertFalse(self.log_in('fern@example.org'))
        self.member.refresh_from_db()
        self.assertIsNone(self.member.user)

        get_user_model().objects.create_superuser('boss', 'boss@example.org')
        sent = len(mail.outbox)
        self.confirm_latest_email()
        self.assertEqual(len(mail.outbox), sent)  # Not a change of address.
        self.assertTrue(self.log_in('fern@example.org'))
        self.member.refresh_from_db()
        self.assertEqual(self.member.user.email, 'fern@example.org')
        self.assertContains(self.client.get('/'), 'Fern Frond')

    def test_member_cannot_open_a_second_account(self):
        self.sign_up('fern@example.org')
        self.confirm_latest_email()
        self.client.logout()

        response = self.sign_up('frond@example.org')
        self.assertContains(response, 'already has an account')
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_two_pending_signups_link_only_the_first_verified(self):
        self.sign_up('fern@example.org')
        self.client.logout()
        self.sign_up('frond@example.org')
        self.assertEqual(get_user_model().objects.count(), 2)

        self.confirm_latest_email()
        self.member.refresh_from_db()
        first = self.member.user
        self.assertEqual(first.email, 'frond@example.org')

        mail.outbox.pop()
        self.confirm_latest_email()
        self.member.refresh_from_db()
        self.assertEqual(self.member.user, first)


class PasswordResetTests(TestCase):
    def setUp(self):
        cache.clear()

    def reset(self, email):
        return self.client.post(
            reverse('account_reset_password'), {'email': email}
        )

    def test_unknown_address_gets_no_email_and_the_same_response(self):
        get_user_model().objects.create_user(
            'fern', 'fern@example.org', PASSWORD
        )
        known = self.reset('fern@example.org')
        self.assertEqual(len(mail.outbox), 1)
        unknown = self.reset('stranger@example.org')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(known.status_code, unknown.status_code)
        self.assertEqual(known.url, unknown.url)
