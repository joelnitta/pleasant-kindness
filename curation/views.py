from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import render

from members.access import member_required

from .models import NEW_DAYS, DataUpdate, Genus, UncheckedName, new_since

SORTS = {
    'new': ('Most new names', lambda row: (-row['new'], -row['total'])),
    'total': ('Most names', lambda row: -row['total']),
    'name': ('A–Z', lambda row: 0),
}


def count_by_genus_name(names):
    """Rows with the number of names, in alphabetical order."""
    return list(
        names.order_by('genus_name').values('genus_name', 'genus').annotate(
            total=Count('pk'), new=Count('pk', filter=Q(created__gte=new_since()))
        )
    )


@member_required
def unchecked_names(request):
    sort = request.GET.get('sort')
    if sort not in SORTS:
        sort = 'new'
    rows = count_by_genus_name(UncheckedName.objects)
    genera = {
        genus.pk: genus for genus in Genus.objects.prefetch_related('curators')
    }
    for row in rows:
        row['genus'] = genera.get(row['genus'])
    rows.sort(key=SORTS[sort][1])

    accepted, other = [], []
    for row in rows:
        is_accepted = row['genus'] and row['genus'].name == row['genus_name']
        (accepted if is_accepted else other).append(row)
    return render(request, 'curation/unchecked_names.html', {
        'accepted': accepted,
        'other': other,
        'total': sum(row['total'] for row in rows),
        'new': sum(row['new'] for row in rows),
        'other_total': sum(row['total'] for row in other),
        'without_curator': sum(
            not row['genus'].curators.all() for row in accepted
        ),
        'update': DataUpdate.objects.first(),
        'new_days': NEW_DAYS,
        'sort': sort,
        'sorts': [(key, label) for key, (label, _) in SORTS.items()],
    })


@member_required
def unchecked_genus(request, genus_name):
    names = list(
        UncheckedName.objects.filter(genus_name=genus_name)
        .select_related('genus')
    )
    accepted = Genus.objects.filter(name=genus_name).first()
    if not names and not accepted:
        raise Http404
    genus = accepted or names[0].genus
    return render(request, 'curation/unchecked_genus.html', {
        'genus_name': genus_name,
        'genus': genus,
        'is_accepted': accepted is not None,
        'names': sorted(names, key=lambda name: not name.is_new),
        'older_names': count_by_genus_name(
            accepted.unchecked_names.exclude(genus_name=genus_name)
        ) if accepted else [],
        'new_days': NEW_DAYS,
    })
