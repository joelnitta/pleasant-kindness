"""Who can edit which genus."""
from collections import defaultdict

from .models import CuratedTaxon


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
