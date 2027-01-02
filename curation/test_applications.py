from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core import mail

from members.models import Member

from .models import CuratorApplication
from .tests import (
    ANN, DAVALLIACEAE, EDITORS, ROSE, TECTARIA, ZOE,
    CurationTestCase,
)

URL = '/curators/apply/'
STAFF_URL = '/staff/curators/'


class ApplicationTests(CurationTestCase):
    def setUp(self):
        super().setUp()
        self.update()
        self.user = get_user_model().objects.create_user(
            'rose', 'rose@example.org')
        self.member = Member.objects.create(
            first_name='Rose', last_name='Flower', user=self.user,
            orcid=ROSE, verified_orcid=ROSE)
        self.client.force_login(self.user)
        self.reviewer = get_user_model().objects.create_superuser(
            'boss', 'boss@example.org')

    def send(self, **changes):
        data = {
            'orcid_name': 'Rose Flower', 'taxa': 'Tectaria',
            'reason': 'I study <b>them</b>.', 'logged_in': 'on',
            'conduct': 'on', 'guidelines': 'on', 'public': 'on',
        } | changes
        return self.client.post(
            URL, {k: v for k, v in data.items() if v is not None}, follow=True)

    def decide(self, status, pk=None):
        self.client.force_login(self.reviewer)
        pk = pk or CuratorApplication.objects.first().pk
        return self.client.post(
            f'{STAFF_URL}{pk}/', {'status': status}, follow=True)

    def test_apply(self):
        response = self.send(taxa=' tectaria, Davalliaceae,, Tectaria ')
        self.assertContains(response, 'waiting for review')
        self.assertIsNone(response.context['form'])
        application = CuratorApplication.objects.get()
        self.assertEqual(application.taxa, [
            [TECTARIA, 'genus', 'Tectaria'],
            [DAVALLIACEAE, 'family', 'Davalliaceae'],
        ])
        self.assertEqual(application.orcid, ROSE)

    def set_orcid(self, orcid, verified=True):
        Member.objects.filter(pk=self.member.pk).update(
            orcid=orcid, verified_orcid=orcid if verified else '')

    def test_needs_a_connected_orcid_account(self):
        for orcid in ['', ROSE]:
            with self.subTest(orcid):
                self.set_orcid(orcid, verified=False)
                page = self.send()
                self.assertContains(page, 'connect your ORCID account')
                self.assertNotContains(page, 'Send application')
        self.assertFalse(CuratorApplication.objects.exists())
        self.set_orcid(ROSE)
        self.assertContains(self.client.get(URL), 'Send application')

    def test_orcid_cannot_be_typed(self):
        self.assertNotContains(self.client.get(URL), 'name="orcid"')
        self.send(orcid=ZOE)
        self.assertEqual(CuratorApplication.objects.get().orcid, ROSE)
        self.member.refresh_from_db()
        self.assertEqual(self.member.orcid, ROSE)

    def test_staff_see_whether_it_is_still_verified(self):
        self.send()
        self.client.force_login(self.reviewer)
        page = self.client.get(STAFF_URL)
        self.assertContains(page, '>Verified<')
        self.assertNotContains(page, 'Not verified')
        self.set_orcid('')
        self.assertContains(self.client.get(STAFF_URL), 'Not verified')

    def test_reviewers_get_an_email_without_personal_details(self):
        self.send()
        message, = mail.outbox
        self.assertEqual(message.to, ['boss@example.org'])
        self.assertIn(f'http://testserver{STAFF_URL}', message.body)
        self.assertNotIn('Rose', message.subject + message.body)

    def test_failed_email_does_not_lose_the_application(self):
        with patch('members.notify.send_mail', side_effect=OSError), \
                self.assertLogs('members.notify', 'ERROR'):
            self.assertContains(self.send(), 'has been sent')
        self.assertEqual(CuratorApplication.objects.count(), 1)

    def test_invalid_applications(self):
        for changes in [
            {'orcid_name': ''},
            {'taxa': 'Humata'}, {'taxa': 'Tectaria, Nonsense'}, {'taxa': ','},
            {'reason': ''}, {'logged_in': None}, {'conduct': None},
            {'guidelines': None}, {'public': None},
        ]:
            with self.subTest(changes):
                response = self.send(**changes)
                self.assertEqual(
                    list(response.context['form'].errors), list(changes))
        self.assertFalse(CuratorApplication.objects.exists())

    def test_taxa_that_are_already_theirs(self):
        """Including a genus in their family."""
        for orcid in [ZOE, ANN]:
            with self.subTest(orcid):
                self.set_orcid(orcid)
                self.assertContains(self.send(taxa='Davallia'), 'already edit')
        self.set_orcid(ZOE)
        self.assertContains(
            self.send(taxa='Davalliaceae'), 'has been sent')

    def test_one_pending_application_at_a_time(self):
        self.send()
        self.send(taxa='Davallia')
        self.assertEqual(CuratorApplication.objects.count(), 1)
        self.decide('declined')
        self.client.force_login(self.user)
        self.assertContains(self.send(taxa='Davallia'), 'not accepted')
        # The old one cannot be reopened now.
        old = CuratorApplication.objects.last()
        self.assertContains(self.decide('pending', old.pk), 'newer application')
        old.refresh_from_db()
        self.assertTrue(old.is_declined)

    def test_from_application_to_rights(self):
        self.send()
        self.client.force_login(self.reviewer)
        page = self.client.get(STAFF_URL)
        self.assertEqual(len(page.context['pending']), 1)
        self.assertContains(page, 'I study &lt;b&gt;them&lt;/b&gt;.')

        page = self.decide('approved')
        self.assertEqual(len(page.context['to_set_up']), 1)
        self.assertContains(page, 'has been accepted')
        self.client.force_login(self.user)
        self.assertContains(self.client.get(URL), 'being set up')

        self.editors = [*EDITORS[:2], ('Rose Flower', ROSE, {TECTARIA})]
        self.update()
        self.assertContains(self.client.get(URL), 'You can edit it in Rhakhis')
        self.client.force_login(self.reviewer)
        self.assertEqual(
            len(self.client.get(STAFF_URL).context['done']), 1)

    def test_home_reminds_reviewers_only(self):
        self.send()
        self.assertNotContains(self.client.get('/'), 'waiting for review')
        self.client.force_login(self.reviewer)
        self.assertContains(self.client.get('/'), '1 is waiting for review')

    def test_undo(self):
        self.send()
        self.decide('approved')
        self.decide('pending')
        application = CuratorApplication.objects.get()
        self.assertTrue(application.is_pending)
        self.assertIsNone(application.decided_by)

    def test_staff_page_shows_applications_to_reviewers_only(self):
        self.send()
        reason = self.member.curator_applications.get().reason
        staff = get_user_model().objects.create_user('staff', is_staff=True)
        self.client.force_login(staff)
        page = self.client.get('/staff/')
        self.assertNotContains(page, 'Curator applications')
        self.assertNotIn('pending', page.context)
        self.client.force_login(self.reviewer)
        self.assertEqual(
            self.client.get('/staff/').context['pending'][0].reason, reason)

    def test_access(self):
        self.send()
        pk = CuratorApplication.objects.get().pk
        self.user.is_staff = True
        self.user.save()
        self.assertEqual(self.client.get(STAFF_URL).status_code, 403)
        response = self.client.post(f'{STAFF_URL}{pk}/', {'status': 'approved'})
        self.assertEqual(response.status_code, 403)
        self.user.user_permissions.add(
            Permission.objects.get(codename='change_curatorapplication'))
        self.assertEqual(self.client.get(STAFF_URL).status_code, 200)
        self.assertEqual(self.client.get(f'{STAFF_URL}{pk}/').status_code, 405)
        self.client.logout()
        for url in [URL, STAFF_URL]:
            self.assertRedirects(
                self.client.get(url), f'/accounts/login/?next={url}')
