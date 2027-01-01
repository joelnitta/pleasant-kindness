"""Who can edit which genus, and how to contact them."""
from collections import defaultdict

from members.models import Member

from .models import CuratedTaxon, Curator, Genus


class CuratorIndex:
    """Finds curators of genera without a database query for each one.

    Leaves out administrators, who look after PPG as a whole.
    """

    def __init__(self):
        self.by_taxon = defaultdict(list)
        taxa = CuratedTaxon.objects.filter(
            curator__is_administrator=False
        ).select_related('curator')
        for taxon in taxa.order_by('curator__name'):
            self.by_taxon[taxon.wfo_id].append(taxon.curator)

    def levels(self, genus):
        """All curators of a genus, from the closest level upwards."""
        return [
            {'rank': rank, 'name': name, 'curators': self.by_taxon[wfo_id]}
            for wfo_id, rank, name in genus.lineage if wfo_id in self.by_taxon
        ]

    def closest(self, genus):
        """The level with the most specific curators, or None."""
        return next(iter(self.levels(genus)), None)


def address_of(member):
    """The address that the member logs in with, or the first one we have."""
    if member.user and member.user.email:
        return member.user.email
    first = min(member.emails.all(), key=lambda email: email.pk, default=None)
    return first.email if first else ''


def members_by_orcid():
    """Active members. One with an account wins if two have the same iD."""
    members = Member.objects.filter(is_active=True).exclude(orcid='')
    return {
        member.orcid: member for member in sorted(
            members.select_related('user').prefetch_related('emails'),
            key=lambda member: member.user is not None,
        )
    }


def curator_list():
    """Each curator with their taxa, contact details and words to search for.

    Like everywhere else, a genus leads to its closest curators only: those of
    its family are found by the genus if it has no curator of its own.
    """
    index = CuratorIndex()
    taxa, words = {}, defaultdict(set)
    for genus in Genus.objects.all():
        names = {name for _, _, name in genus.lineage}
        taxa.update({pk: (rank, name) for pk, rank, name in genus.lineage})
        for curator in (index.closest(genus) or {'curators': []})['curators']:
            words[curator.orcid] |= names
    members = members_by_orcid()
    rows = []
    curators = Curator.objects.filter(is_administrator=False)
    for curator in curators.prefetch_related('taxa'):
        member = members.get(curator.orcid)
        own = sorted(
            taxa[taxon.wfo_id][::-1] for taxon in curator.taxa.all()
            if taxon.wfo_id in taxa
        )
        names = [name for name, _ in own]
        rows.append({
            'curator': curator,
            'member': member,
            'hides_email': bool(member and member.hide_email),
            'address': (
                address_of(member) if member and not member.hide_email else ''
            ),
            'taxa': [{'name': name, 'rank': rank} for name, rank in own],
            'search': ' '.join(sorted(words[curator.orcid] | set(names))),
        })
    return rows
