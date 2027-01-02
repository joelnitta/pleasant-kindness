import re

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models


def normalize_email(email):
    return (email or '').strip().lower()


class Member(models.Model):
    """A person in PPG, whether or not they have a website account."""

    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150)
    institution = models.CharField(max_length=300, blank=True)
    other_institutions = models.TextField(
        blank=True, max_length=2000, help_text='One per line.'
    )
    country = models.CharField(max_length=100, blank=True)
    orcid = models.CharField(
        'ORCID iD',
        max_length=19,
        blank=True,
        validators=[RegexValidator(
            r'^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$',
            'Enter an ORCID iD like 0000-0002-1825-0097.',
        )],
    )
    github_username = models.CharField(
        'GitHub username',
        max_length=39,
        blank=True,
        validators=[RegexValidator(
            r'^[A-Za-z0-9]+(-[A-Za-z0-9]+)*-?$',
            'Enter only the username, like fern-frond.',
        )],
    )
    # What ORCID and GitHub confirmed. An ID counts as verified only while it is
    # the same as this, so changing it anywhere makes it unverified again.
    verified_orcid = models.CharField(
        'verified ORCID iD', max_length=19, blank=True, editable=False
    )
    verified_github_username = models.CharField(
        max_length=39, blank=True, editable=False
    )
    is_active = models.BooleanField(
        'active',
        default=True,
        help_text='Inactive members cannot sign up or use member pages.',
    )
    hide_from_leaderboard = models.BooleanField(default=False)
    details_edited_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When the member last edited their own details. Imports leave '
                  'these details alone.',
    )
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='member',
        help_text='Linked automatically once the member verifies their email.',
    )

    class Meta:
        ordering = ['last_name', 'first_name']
        constraints = [
            models.UniqueConstraint(
                fields=[field],
                condition=~models.Q(**{field: ''}),
                name=f'one_member_per_{field}',
            )
            for field in ('verified_orcid', 'verified_github_username')
        ]

    def __str__(self):
        return f'{self.first_name} {self.last_name}'.strip()

    def has_verified(self, field):
        """Whether the member proved that their ID in this field is theirs."""
        value = getattr(self, field)
        return bool(value) and value == getattr(self, f'verified_{field}')

    @property
    def orcid_is_verified(self):
        return self.has_verified('orcid')

    @property
    def greeting_name(self):
        """The first name without initials, unless there is nothing else."""
        names = [
            name for name in self.first_name.split()
            if not re.fullmatch(r'\w\.?(-?\w\.)*', name)
        ]
        return ' '.join(names) or self.first_name


class MemberEmail(models.Model):
    """An address a member may sign up with. A member can have several."""

    member = models.ForeignKey(
        Member, on_delete=models.CASCADE, related_name='emails'
    )
    email = models.EmailField(unique=True)

    class Meta:
        ordering = ['email']

    def __str__(self):
        return self.email

    def clean(self):
        self.email = normalize_email(self.email)

    def save(self, *args, **kwargs):
        self.email = normalize_email(self.email)
        super().save(*args, **kwargs)
