from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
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
