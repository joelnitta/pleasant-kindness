"""Applications to become a curator, or to curate more taxa."""
import logging

from django.contrib.auth import get_user_model
from django.core.mail import send_mail

from .models import Curator, Genus

logger = logging.getLogger(__name__)

REVIEW_PERMISSION = 'curation.change_curatorapplication'
# Administrators (class and above) are arranged separately.
RANKS = {'genus', 'subfamily', 'family', 'suborder', 'order'}


def available_taxa():
    """Taxa that can be applied for: {name: lineage, starting with itself}."""
    return {
        taxon[2]: genus.lineage[position:]
        for genus in Genus.objects.all()
        for position, taxon in enumerate(genus.lineage)
        if taxon[1] in RANKS
    }


def editable_taxa(orcid):
    """WFO IDs of the taxa assigned to a person in Rhakhis."""
    curator = Curator.objects.filter(orcid=orcid).first() if orcid else None
    return set(curator.taxa.values_list('wfo_id', flat=True)) if curator else set()


def can_edit(lineage, assigned):
    """Whether a taxon, or anything above it, is among the assigned taxa."""
    return any(wfo_id in assigned for wfo_id, _, _ in lineage)


def taxa_without_rights(application, available=None):
    """Names of the taxa that the applicant cannot edit in Rhakhis yet."""
    available = available_taxa() if available is None else available
    assigned = editable_taxa(application.orcid)
    return [
        taxon[2] for taxon in application.taxa
        if not can_edit([taxon, *available.get(taxon[2], [])], assigned)
    ]


def notify_reviewers(url):
    """Tell reviewers about a new application, without personal details."""
    reviewers = get_user_model().objects.with_perm(
        REVIEW_PERMISSION,
        backend='django.contrib.auth.backends.ModelBackend',
    )
    addresses = [user.email for user in reviewers if user.email]
    try:
        if addresses:
            send_mail(
                'New PPG curator application',
                f'A member has applied to be a curator. Review it here:\n\n{url}\n',
                None, addresses,
            )
    except Exception:  # The application is saved, so don't show an error.
        logger.exception('Could not email reviewers about an application')


def reply_text(application):
    """A message to send to the applicant, depending on the decision."""
    names = ', '.join(taxon[2] for taxon in application.taxa)
    greeting = f'Dear {application.member},\n\n'
    closing = '\n\nBest wishes,\nPPG Coordinating Committee'
    if application.status == application.Status.DECLINED:
        return (
            f'{greeting}Thank you for applying to curate {names} for PPG. We are '
            'sorry that we cannot add you as a curator of these taxa at this '
            f'time.{closing}'
        )
    return (
        f'{greeting}Thank you for volunteering to curate {names} for PPG. Your '
        'application has been accepted, and you can now edit these taxa in '
        'Rhakhis:\nhttps://rhakhis-live.rbge.info/\n\nBefore you start, please '
        "read the Curator's Guide and practise on the test server:\n"
        f'https://pteridogroup.github.io/curators.html{closing}'
    )
