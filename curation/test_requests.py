from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from members.models import Member, MemberEmail
from voting.github import GitHubError

from .curators import address_of
from .importer import find_genera
from .models import RequestNotice, TaxonomicRequest
from .taxonomic_requests import fetch_requests, read_sections
from .tests import ANN, NAMES, ZOE, CurationTestCase, taxon

URL = '/staff/requests/'
BODY = '''### Name of the person(s) making the request

_No response_

### Name of taxon

Davallia nova L., Humata repens L.

### WFO ID

https://list.worldfloraonline.org/rhakhis/ui/index.html#wfo-0000000010, wfo-0000000012

### Type of change

Sink into synonymy

### Description of change

It is <b>not</b> new.

### References

A book.

### List the numbers of any related issues

#1

### Code of Conduct

- [x] I agree'''


def issue(number=7, title='Synonymize Davallia nova', body=BODY, login='fern'):
    return {
        'number': number, 'title': title, 'body': body,
        'html_url': f'https://github.com/pteridogroup/ppg/issues/{number}',
        'user': {'login': login},
        'created_at': '2027-01-01T00:00:00Z',
    }


class ReadingTests(SimpleTestCase):
    def test_sections(self):
        sections = read_sections(BODY.replace('\n', '\r\n'))
        self.assertEqual(sections['requested_by'], '')
        self.assertEqual(sections['names'], 'Davallia nova L., Humata repens L.')
        self.assertEqual(sections['change_type'], 'Sink into synonymy')
        self.assertEqual(
            sections['description'],
            'It is <b>not</b> new.\n\n### References\n\nA book.')

    def test_free_text_and_empty_issues(self):
        for body in [None, '', 'Just text']:
            self.assertEqual(set(read_sections(body).values()), {''})

    def test_unexpected_answer(self):
        with patch('curation.taxonomic_requests.read_open_issues',
                   return_value=[{'number': 1}]), \
                self.assertLogs('curation.taxonomic_requests'), \
                self.assertRaises(GitHubError):
            fetch_requests()

    def test_genera(self):
        rows = NAMES + [
            taxon(20, 'Tectaria vera', 'species', 'accepted', parent=5),
            taxon(21, 'Davallia falsa', 'species', 'synonym', accepted=20),
        ]
        vera, falsa, humata, ghost = (
            f'wfo-{pk:010}' for pk in (20, 21, 12, 777))
        for title, names, ids, expected in [
            # Where the names are placed now, not the genus in the name.
            ('Fix it', 'Davallia falsa', falsa, ['Tectaria']),
            # The genus that the name should move to.
            ('Move to Davallia', '', vera, ['Davallia', 'Tectaria']),
            # Unchecked names have no place yet.
            ('Fix it', '', humata, ['Davallia']),
            # Names that are not in Rhakhis, or whose ID is wrong.
            ('Fix it', 'Tectaria nova', 'not yet in WFO', ['Tectaria']),
            ('Fix it', 'Tectaria nova', '', ['Tectaria']),
            ('Fix it', 'Davallia x, Tectaria nova', f'{ghost}, {humata}',
             ['Davallia', 'Tectaria']),
            ('Fix it', 'Davallia x, Tectaria nova',
             f'{humata}, not yet in WFO', ['Davallia', 'Tectaria']),
            # Not a genus, or not clear which one.
            ('Accept Aspidium', 'Mystery plant', '', []),
        ]:
            with self.subTest(title=title, names=names, ids=ids):
                self.assertEqual(find_genera(title, names, ids, rows), expected)


class RequestTests(CurationTestCase):
    def setUp(self):
        super().setUp()
        self.issues = [issue()]
        patcher = patch(
            'curation.taxonomic_requests.read_open_issues',
            lambda label: self.issues)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.update()
        self.boss = get_user_model().objects.create_superuser(
            'boss', 'boss@example.org')
        self.client.force_login(self.boss)
        self.zoe = self.member('Zoë M.', ZOE, 'zoe@example.org')
        self.ann = self.member('Ann', ANN, 'ann@example.org')

    def member(self, name, orcid, email):
        member = Member.objects.create(
            first_name=name, last_name='Test', orcid=orcid)
        MemberEmail.objects.create(member=member, email=email)
        return member

    def fetch(self, **env):
        out = StringIO()
        with patch.dict('os.environ', {'SITE_URL': ''} | env):
            call_command('update_requests', stdout=out)
        return out.getvalue()

    def act(self, action, *members, number=7):
        return self.client.post(f'{URL}{number}/', {
            'action': action, 'member': [member.pk for member in members],
        }, follow=True)

    def request(self):
        return TaxonomicRequest.objects.get(issue_number=7)

    def test_command_tells_staff_but_not_curators(self):
        self.fetch(SITE_URL='https://ppg.example.org/')
        message, = mail.outbox
        self.assertEqual(message.to, ['boss@example.org'])
        self.assertIn('#7 Synonymize Davallia nova', message.body)
        self.assertIn(f'https://ppg.example.org{URL}', message.body)
        self.fetch(SITE_URL='https://ppg.example.org/')
        self.assertEqual(len(mail.outbox), 1)

    def test_command_without_site_address(self):
        self.assertIn('staff were not emailed', self.fetch())
        self.assertFalse(mail.outbox)
        self.assertEqual(self.request().genera, ['Davallia'])

    def test_names_are_only_downloaded_if_needed(self):
        self.fetch()
        with patch('curation.importer.read_csv', side_effect=AssertionError):
            self.fetch()

    def test_edits_on_github_count_until_someone_decides(self):
        self.fetch()
        self.issues = [issue(title='Move to Tectaria')]
        self.fetch()
        self.assertEqual(self.request().genera, ['Davallia', 'Tectaria'])
        self.act('dismiss')
        self.issues = [issue(title='Something else')]
        self.fetch()
        self.assertEqual(self.request().title, 'Move to Tectaria')

    def test_closed_requests_disappear_and_can_come_back(self):
        self.fetch()
        self.issues = []
        self.fetch()
        self.assertNotContains(self.client.get(URL), 'Davallia nova')
        self.assertEqual(
            self.client.post(f'{URL}7/', {'action': 'dismiss'}).status_code, 404)
        self.issues = [issue()]
        self.fetch()
        self.assertContains(self.client.get(URL), 'Davallia nova')

    def test_github_problem_keeps_the_requests(self):
        self.fetch()
        with patch('curation.importer.fetch_requests',
                   side_effect=GitHubError('down')), \
                self.assertRaises(CommandError):
            self.fetch()
        self.assertTrue(self.request().is_open)

    def test_email_goes_to_the_closest_curator(self):
        """Zoë has the genus, Ann only its family."""
        self.fetch()
        page = self.client.get(URL)
        self.assertContains(page, 'Zoë M. Test')
        self.assertNotContains(page, 'Ann Test')
        self.assertNotContains(page, '<b>not</b>')
        response = self.act('notify', self.zoe)
        self.assertContains(response, 'Emailed Zoë M. Test about #7')
        message, = mail.outbox
        self.assertEqual(message.to, ['zoe@example.org'])
        self.assertEqual(message.reply_to, ['boss@example.org'])
        self.assertEqual(
            message.subject, 'PPG request #7: Synonymize Davallia nova')
        for text in ['Dear Zoë,', 'curator of Davallia.', 'issues/7',
                     'Requested by: fern', 'It is <b>not</b> new.']:
            self.assertIn(text, message.body)

    def test_nobody_is_emailed_twice(self):
        self.fetch()
        self.act('notify', self.zoe)
        self.act('notify', self.zoe)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(RequestNotice.objects.count(), 1)

    def test_only_curators_of_the_request_can_be_emailed(self):
        self.fetch()
        self.assertContains(self.act('notify', self.ann), 'at least one')
        self.assertContains(self.act('notify'), 'at least one')
        self.assertFalse(mail.outbox)
        self.assertTrue(self.request().is_new)

    def test_failed_email_can_be_sent_again(self):
        self.fetch()
        with patch('curation.taxonomic_requests.EmailMessage.send',
                   side_effect=OSError), \
                self.assertLogs('curation.taxonomic_requests', 'ERROR'):
            self.assertContains(
                self.act('notify', self.zoe), 'Could not email Zoë M. Test')
        self.assertTrue(self.request().is_new)
        self.act('notify', self.zoe)
        self.assertEqual(len(mail.outbox), 1)

    def test_curators_without_an_address(self):
        self.zoe.is_active = False
        self.zoe.save()
        self.fetch()
        page = self.client.get(URL)
        self.assertContains(page, 'be emailed from here')
        self.assertNotContains(page, 'Send email')

    def test_staff_can_email_curators_who_hide_their_address(self):
        self.zoe.hide_email = True
        self.zoe.save()
        self.fetch()
        self.act('notify', self.zoe)
        self.assertEqual(mail.outbox[0].to, ['zoe@example.org'])

    def test_the_author_is_not_ticked(self):
        self.zoe.github_username = 'FERN'
        self.zoe.save()
        self.fetch()
        page = self.client.get(URL)
        self.assertContains(page, 'who made this request')
        self.assertNotContains(page, ' checked>')

    def test_login_address_comes_first(self):
        MemberEmail.objects.create(member=self.zoe, email='a@example.org')
        self.assertEqual(address_of(self.zoe), 'zoe@example.org')
        self.zoe.user = get_user_model().objects.create_user(
            'zoe', 'login@example.org')
        self.assertEqual(address_of(self.zoe), 'login@example.org')

    def test_dismiss_and_undo(self):
        self.fetch()
        self.assertContains(self.client.get('/'), 'Review requests')
        self.assertContains(self.client.get('/staff/'), '#7 Synonymize')
        self.act('dismiss')
        self.assertNotContains(self.client.get('/'), 'Review requests')
        self.assertTrue(self.request().is_dismissed)
        self.act('undo')
        self.assertTrue(self.request().is_new)
        self.assertEqual(
            self.client.post(f'{URL}7/', {'action': 'x'}).status_code, 404)

    def test_staff_only(self):
        self.fetch()
        self.client.force_login(
            get_user_model().objects.create_user('kim', 'kim@example.org'))
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.assertEqual(
            self.client.post(f'{URL}7/', {'action': 'notify'}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(URL).status_code, 302)
