"""Unchecked names, curators, curator applications and taxonomic requests.

Curator, CuratedTaxon, EditCount, Genus and UncheckedName are copies of data from elsewhere.
Each update replaces them as a whole (importer.py), so never link to them from
other models.
"""
import re
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from members.models import Member

NEW_DAYS = 90
RHAKHIS_URL = 'https://rhakhis-live.rbge.info/'
# Words in a name that are not in italics, such as "var." and "[unranked]".
RANK_MARKER = re.compile(r'^(\[.*\]|[a-z]+\.)$')


def new_since():
    """Names added to Rhakhis on or after this date count as new."""
    return timezone.now().date() - timedelta(days=NEW_DAYS)


class Curator(models.Model):
    """Someone who can edit at least one PPG taxon in Rhakhis."""

    name = models.CharField(max_length=300)
    orcid = models.CharField(max_length=19, unique=True)
    is_administrator = models.BooleanField(
        default=False,
        help_text='Can edit a whole class or more. Not listed as a curator.',
    )

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        # Not by primary key, because that changes with every update.
        return reverse('curator', args=[self.orcid])


class CuratedTaxon(models.Model):
    """A taxon that a curator can edit, with everything below it."""

    curator = models.ForeignKey(
        Curator, on_delete=models.CASCADE, related_name='taxa'
    )
    wfo_id = models.CharField(max_length=14)

    class Meta:
        verbose_name_plural = 'curated taxa'
        constraints = [
            models.UniqueConstraint(
                fields=['curator', 'wfo_id'], name='one_row_per_curated_taxon'
            ),
        ]

    def __str__(self):
        return f'{self.curator}: {self.wfo_id}'


class Genus(models.Model):
    """A genus accepted by PPG."""

    name = models.CharField(max_length=200, unique=True)
    family = models.CharField(max_length=200, blank=True)
    lineage = models.JSONField(
        default=list,
        help_text='[WFO ID, rank, name] of the genus and each taxon above it.',
    )

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'genera'

    def __str__(self):
        return self.name


class UncheckedName(models.Model):
    """A name in Rhakhis that no curator has placed yet."""

    wfo_id = models.CharField(max_length=14, unique=True)
    name = models.CharField(max_length=500)
    authors = models.CharField(max_length=500, blank=True)
    published_in = models.TextField(blank=True)
    created = models.DateField()
    genus_name = models.CharField(
        max_length=200, db_index=True, help_text='As written in the name.'
    )
    genus = models.ForeignKey(
        Genus,
        on_delete=models.CASCADE,
        null=True,
        related_name='unchecked_names',
        help_text='The accepted genus. If genus_name is a synonym, the genus '
                  'it is a synonym of. Empty if neither is known.',
    )

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def rhakhis_url(self):
        return f'{RHAKHIS_URL}#{self.wfo_id}'

    @property
    def is_new(self):
        return self.created >= new_since()

    @property
    def formatted(self):
        """The name in italics, except for rank markers."""
        return format_html_join(
            ' ', '{}',
            ((word if RANK_MARKER.match(word)
              else format_html('<i>{}</i>', word),)
             for word in self.name.split()),
        )


class DataUpdate(models.Model):
    """A successful update. Kept, so that progress can be followed."""

    finished_at = models.DateTimeField(auto_now_add=True)
    data_date = models.DateField(help_text='Date of the last change in the data.')
    unchecked = models.PositiveIntegerField()

    class Meta:
        ordering = ['-finished_at', '-pk']

    def __str__(self):
        return f'{self.data_date}: {self.unchecked} unchecked names'


class ResolvedName(models.Model):
    """A name that was unchecked until a curator or someone else placed it."""

    wfo_id = models.CharField(max_length=14, unique=True)
    name = models.CharField(max_length=500)
    genus = models.CharField(
        max_length=200, blank=True,
        help_text='The accepted genus that the name was listed under.',
    )
    resolved_on = models.DateField()
    editor_orcid = models.CharField(
        max_length=19, blank=True, help_text='The last person to edit it.'
    )
    editor_checked = models.BooleanField(
        default=False, help_text='Whether Rhakhis was asked for the editor.'
    )

    class Meta:
        ordering = ['-resolved_on', 'name']

    def __str__(self):
        return self.name


class EditCount(models.Model):
    """How many names a person was the last to edit in Rhakhis."""

    orcid = models.CharField(max_length=19, unique=True)
    month = models.PositiveIntegerField(default=0, help_text='Last 30 days.')
    year = models.PositiveIntegerField(default=0, help_text='Last 365 days.')

    def __str__(self):
        return f'{self.orcid}: {self.year}'


class CuratorApplication(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'To review'
        APPROVED = 'approved', 'Accepted'
        DECLINED = 'declined', 'Declined'

    member = models.ForeignKey(
        Member, on_delete=models.CASCADE, related_name='curator_applications'
    )
    orcid = models.CharField('ORCID iD', max_length=19)
    orcid_name = models.CharField('name in ORCID profile', max_length=300)
    taxa = models.JSONField(help_text='[WFO ID, rank, name] of each taxon.')
    reason = models.TextField()
    status = models.CharField(
        max_length=10, choices=Status, default=Status.PENDING
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='+',
    )

    class Meta:
        ordering = ['-submitted_at', '-pk']
        constraints = [
            models.UniqueConstraint(
                fields=['member'],
                condition=models.Q(status='pending'),
                name='one_pending_application_per_member',
            ),
        ]

    def __str__(self):
        return f'{self.member}: {self.taxa_names}'

    @property
    def orcid_is_verified(self):
        return bool(self.orcid) and self.orcid == self.member.verified_orcid

    @property
    def taxa_names(self):
        return ', '.join(name for _, _, name in self.taxa)

    @property
    def is_pending(self):
        return self.status == self.Status.PENDING

    @property
    def is_approved(self):
        return self.status == self.Status.APPROVED

    @property
    def is_declined(self):
        return self.status == self.Status.DECLINED


class TaxonomicRequest(models.Model):
    """A GitHub issue asking for a change at species level or below."""

    class Status(models.TextChoices):
        NEW = 'new', 'To review'
        NOTIFIED = 'notified', 'Curators emailed'
        DISMISSED = 'dismissed', 'No email needed'

    issue_number = models.PositiveIntegerField(unique=True)
    title = models.CharField(max_length=300)
    url = models.URLField()
    author = models.CharField('GitHub username', max_length=100)
    requested_by = models.TextField(blank=True)
    names = models.TextField(blank=True)
    wfo_ids = models.TextField('WFO IDs', blank=True, help_text='As written.')
    change_type = models.TextField(blank=True)
    description = models.TextField(blank=True)
    genera = models.JSONField(
        default=list, help_text='Names of the accepted genera it is about.'
    )
    submitted_at = models.DateTimeField()
    is_open = models.BooleanField(default=True)
    status = models.CharField(max_length=10, choices=Status, default=Status.NEW)

    class Meta:
        ordering = ['-issue_number']

    def __str__(self):
        return f'#{self.issue_number} {self.title}'

    @property
    def is_new(self):
        return self.status == self.Status.NEW

    @property
    def is_dismissed(self):
        return self.status == self.Status.DISMISSED


class RequestNotice(models.Model):
    """An email to a curator about a request, so that nobody gets it twice."""

    request = models.ForeignKey(
        TaxonomicRequest, on_delete=models.CASCADE, related_name='notices'
    )
    member = models.ForeignKey(
        Member, on_delete=models.CASCADE, related_name='+'
    )
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['sent_at', 'pk']
        constraints = [
            models.UniqueConstraint(
                fields=['request', 'member'],
                name='one_notice_per_request_and_member',
            ),
        ]

    def __str__(self):
        return f'{self.request}: {self.member}'
