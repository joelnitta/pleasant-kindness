"""Who has been active, and how the unchecked names are going down."""
from collections import Counter
from datetime import timedelta

from django.utils import timezone

from members.models import Member

from .models import Curator, DataUpdate, EditCount, ResolvedName, UncheckedName

DAYS = 365


def leaderboard():
    since = timezone.now().date() - timedelta(days=DAYS)
    resolved = list(
        ResolvedName.objects.filter(resolved_on__gte=since)
        .values_list('editor_orcid', 'genus')
    )
    by_person = Counter(orcid for orcid, _ in resolved)
    edits = {count.orcid: count for count in EditCount.objects.all()}

    hidden = set(
        Member.objects.filter(hide_from_leaderboard=True)
        .values_list('orcid', flat=True)
    )

    rows, administrator_edits = [], 0
    for curator in Curator.objects.all():
        count = edits.get(curator.orcid)
        row = {
            'curator': curator,
            'resolved': by_person[curator.orcid],
            'month': count.month if count else 0,
            'year': count.year if count else 0,
        }
        if curator.is_administrator:
            administrator_edits += row['year']
        elif curator.orcid not in hidden and (row['resolved'] or row['year']):
            rows.append(row)
    rows.sort(key=lambda row: (-row['resolved'], -row['year']))

    unchecked = Counter(
        UncheckedName.objects.filter(genus__isnull=False)
        .values_list('genus__name', flat=True)
    )
    genera = Counter(genus for _, genus in resolved if genus)
    return {
        'rows': rows,
        'administrator_edits': administrator_edits,
        'resolved': len(resolved),
        'resolved_by_others': len(resolved) - sum(r['resolved'] for r in rows),
        'genera': [
            {'name': name, 'resolved': count, 'unchecked': unchecked[name]}
            for name, count in sorted(
                genera.items(), key=lambda item: (-item[1], item[0]))
        ],
        'update': DataUpdate.objects.first(),
        'first_update': DataUpdate.objects.last(),
    }
