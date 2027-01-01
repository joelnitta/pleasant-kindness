"""Who can edit which genus."""
from collections import defaultdict

from .models import CuratedTaxon

# Curators of these look after PPG as a whole, so a genus that has only them
# counts as having no curator yet.
BROAD_RANKS = {'class', 'subclass', 'phylum', 'kingdom'}


class CuratorIndex:
    """Finds curators of genera without a database query for each one."""

    def __init__(self):
        self.by_taxon = defaultdict(list)
        taxa = CuratedTaxon.objects.select_related('curator')
        for taxon in taxa.order_by('curator__name'):
            self.by_taxon[taxon.wfo_id].append(taxon.curator)

    def levels(self, genus):
        """Everyone who can edit a genus, from the closest level upwards."""
        return [
            {'rank': rank, 'name': name, 'curators': self.by_taxon[wfo_id]}
            for wfo_id, rank, name in genus.lineage if wfo_id in self.by_taxon
        ]

    def closest(self, genus):
        """The level with the most specific curators, or None."""
        level = next(iter(self.levels(genus)), None)
        return level if level and level['rank'] not in BROAD_RANKS else None
