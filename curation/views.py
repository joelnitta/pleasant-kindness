from django.contrib import messages
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import redirect, render

from members.access import member_required

from .curators import CuratorIndex
from .forms import OrcidForm
from .models import (
    NEW_DAYS, Curator, DataUpdate, Genus, UncheckedName, new_since,
)


def count_by_genus_name(names):
    """Rows with the number of names, in alphabetical order."""
    return list(
        names.order_by('genus_name').values('genus_name', 'genus').annotate(
            total=Count('pk'), new=Count('pk', filter=Q(created__gte=new_since()))
        )
    )


@member_required
def unchecked_names(request):
    rows = count_by_genus_name(UncheckedName.objects)
    genera = Genus.objects.in_bulk()
    index = CuratorIndex()
    for row in rows:
        row['genus'] = genera.get(row['genus'])
        row['level'] = row['genus'] and index.closest(row['genus'])
    rows.sort(key=lambda row: (-row['new'], -row['total']))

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
        'without_curator': sum(not row['level'] for row in accepted),
        'update': DataUpdate.objects.first(),
        'new_days': NEW_DAYS,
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
        'levels': CuratorIndex().levels(genus) if genus else [],
        'names': sorted(names, key=lambda name: not name.is_new),
        'older_names': count_by_genus_name(
            accepted.unchecked_names.exclude(genus_name=genus_name)
        ) if accepted else [],
        'new_days': NEW_DAYS,
    })


@member_required
def my_genera(request):
    """The genera that the member can edit in Rhakhis, matched by ORCID iD."""
    # A separate copy, so that an invalid ORCID iD is not shown as saved.
    form = OrcidForm(
        request.POST if request.method == 'POST' else None,
        instance=type(request.member).objects.get(pk=request.member.pk),
    )
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Your ORCID iD has been saved.')
        return redirect('my_genera')

    curator = Curator.objects.filter(
        orcid=request.member.orcid).first() if request.member.orcid else None
    rows = genera_of(curator) if curator else []
    return render(request, 'curation/my_genera.html', {
        'form': form,
        'curator': curator,
        'rows': rows,
        'total': sum(row['total'] for row in rows),
        'new': sum(row['new'] for row in rows),
        'new_days': NEW_DAYS,
    })


def genera_of(curator):
    """Everything a curator can edit, with the most new names first."""
    taxa = set(curator.taxa.values_list('wfo_id', flat=True))
    rows = {}
    for genus in Genus.objects.all():
        through = next(
            (f'{rank} {name}' for wfo_id, rank, name in genus.lineage
             if wfo_id in taxa), None
        )
        if through:
            rows[genus.pk] = {
                'genus': genus, 'through': through,
                'new': 0, 'total': 0, 'older': 0,
            }
    for count in count_by_genus_name(UncheckedName.objects):
        row = rows.get(count['genus'])
        if row and row['genus'].name == count['genus_name']:
            row['new'] = count['new']
            row['total'] = count['total']
        elif row:
            row['older'] += count['total']
    return sorted(
        rows.values(), key=lambda row: (-row['new'], -row['total'])
    )
