"""Copies of public data, replaced as a whole by each update (importer.py)."""
import re
from datetime import timedelta

from django.db import models
from django.utils import timezone
from django.utils.html import format_html, format_html_join

NEW_DAYS = 90
RHAKHIS_URL = 'https://rhakhis-live.rbge.info/'
# Words in a name that are not in italics, such as "var." and "[unranked]".
RANK_MARKER = re.compile(r'^(\[.*\]|[a-z]+\.)$')


def new_since():
    """Names added to Rhakhis on or after this date count as new."""
    return timezone.now().date() - timedelta(days=NEW_DAYS)


class Curator(models.Model):
    name = models.CharField(max_length=300)
    orcid = models.CharField(max_length=19, unique=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Genus(models.Model):
    """A genus accepted by PPG."""

    name = models.CharField(max_length=200, unique=True)
    family = models.CharField(max_length=200, blank=True)
    curators = models.ManyToManyField(Curator, related_name='genera')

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
