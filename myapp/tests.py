import json
import os
import re
import subprocess
import sys
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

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

    def test_members_page_requires_login(self):
        url = reverse('members')
        self.assertRedirects(
            self.client.get(url), f"{reverse('account_login')}?next={url}"
        )
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_staff_page_requires_staff(self):
        url = reverse('staff_dashboard')
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_unknown_page_uses_site_styling(self):
        response = self.client.get('/no-such-page/')
        self.assertContains(response, 'PPG Members Portal', status_code=404)


@patch(
    'myapp.adapters.load_allowed_member_emails',
    return_value={'fern@example.org'},
)
class SignupTests(TestCase):
    def sign_up(self, email):
        return self.client.post(reverse('account_signup'), {
            'username': 'fern', 'email': email,
            'password1': PASSWORD, 'password2': PASSWORD,
        })

    def test_unlisted_email_is_rejected(self, _emails):
        response = self.sign_up('stranger@example.org')
        self.assertContains(response, 'not listed in the approved member')
        self.assertFalse(get_user_model().objects.exists())

    def test_listed_email_must_be_verified_before_login(self, _emails):
        self.sign_up('Fern@Example.org')
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertTrue(message.subject.startswith('[PPG Members Portal]'))
        self.assertIn('Pteridophyte Phylogeny Group', message.body)
        self.assertNotIn('example.com', message.body)
        login = {'login': 'fern@example.org', 'password': PASSWORD}

        self.client.post(reverse('account_login'), login)
        self.assertNotIn('_auth_user_id', self.client.session)

        path = re.search(
            r'https?://[^/\s]+(/\S*confirm-email/\S+)', mail.outbox[0].body
        ).group(1)
        self.client.post(path)
        self.client.post(reverse('account_login'), login)
        self.assertIn('_auth_user_id', self.client.session)


class PasswordResetTests(TestCase):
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
