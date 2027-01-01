from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from members.access import member_required

from . import applications, taxonomic_requests
from .curators import CuratorIndex, curator_list
from .forms import ApplicationForm
from .leaderboard import leaderboard as leaderboard_data
from .models import (
    NEW_DAYS, RHAKHIS_URL, Curator, CuratorApplication, DataUpdate, Genus,
    TaxonomicRequest, UncheckedName, new_since,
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
    """All genera, with the most unchecked names first."""
    rows = count_by_genus_name(UncheckedName.objects)
    genera = Genus.objects.in_bulk()
    with_names = {row['genus_name'] for row in rows}
    rows += [
        {'genus_name': genus.name, 'genus': genus.pk, 'total': 0, 'new': 0}
        for genus in genera.values() if genus.name not in with_names
    ]
    index = CuratorIndex()
    for row in rows:
        row['genus'] = genera.get(row['genus'])
        row['level'] = row['genus'] and index.closest(row['genus'])
    rows.sort(key=lambda row: (-row['total'], -row['new'], row['genus_name']))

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
def curators(request):
    return render(request, 'curation/curators.html', {'rows': curator_list()})


@member_required
def curator(request, orcid):
    """How to contact a curator, and what they look after."""
    row = next(
        (row for row in curator_list() if row['curator'].orcid == orcid), None
    )
    if row is None:
        raise Http404
    return render(request, 'curation/curator.html', {
        **row,
        'has_higher_taxa': any(t['rank'] != 'genus' for t in row['taxa']),
        'genera': sorted(
            (found['genus'] for found in genera_of(row['curator'])),
            key=lambda genus: genus.name,
        ),
    })


@member_required
def leaderboard(request):
    return render(request, 'curation/leaderboard.html', leaderboard_data())


@member_required
def my_genera(request):
    """The genera that the member can edit in Rhakhis, matched by ORCID iD."""
    curator = Curator.objects.filter(
        orcid=request.member.orcid).first() if request.member.orcid else None
    rows = genera_of(curator) if curator else []
    return render(request, 'curation/my_genera.html', {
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


@member_required
def apply(request):
    """Apply to become a curator, and see the state of earlier applications."""
    member = request.member
    earlier = list(member.curator_applications.all())
    form = None
    if not any(application.is_pending for application in earlier):
        form = ApplicationForm(
            request.POST if request.method == 'POST' else None, member=member
        )
        if request.method == 'POST' and form.is_valid():
            save_application(request, form)
            return redirect('apply_as_curator')
    available = applications.available_taxa()
    for application in earlier:
        application.without_rights = applications.taxa_without_rights(
            application, available
        )
    return render(request, 'curation/apply.html', {
        'applications': earlier, 'form': form,
    })


def save_application(request, form):
    data = form.cleaned_data
    try:
        with transaction.atomic():
            CuratorApplication.objects.create(
                member=request.member,
                orcid=data['orcid'],
                orcid_name=data['orcid_name'],
                taxa=data['taxa'],
                reason=data['reason'],
            )
            request.member.orcid = data['orcid']
            request.member.save(update_fields=['orcid'])
    except IntegrityError:
        return  # Sent twice, for example by a double click.
    messages.success(request, 'Thank you! Your application has been sent.')
    applications.notify_reviewers(
        request.build_absolute_uri(reverse('manage_applications'))
    )


def staff_required(permission):
    """Only for people with a permission. Others get a "forbidden" page."""
    permitted = permission_required(permission, raise_exception=True)
    return lambda view: login_required(permitted(view))


reviewer_required = staff_required(applications.REVIEW_PERMISSION)
requests_required = staff_required(taxonomic_requests.PERMISSION)


def sorted_applications():
    """All applications, with what reviewers need, by what has to be done."""
    available = applications.available_taxa()
    index = CuratorIndex()
    pending, to_set_up, done = [], [], []
    for application in CuratorApplication.objects.select_related(
        'member__user', 'decided_by__member'
    ):
        application.taxa_details = [
            {
                'name': name, 'rank': rank, 'url': f'{RHAKHIS_URL}#{wfo_id}',
                'curators': index.by_taxon.get(wfo_id, []),
            }
            for wfo_id, rank, name in application.taxa
        ]
        application.reply = applications.reply_text(application)
        if application.is_pending:
            pending.append(application)
        elif application.is_approved and applications.taxa_without_rights(
            application, available
        ):
            to_set_up.append(application)
        else:
            done.append(application)
    return {'pending': pending, 'to_set_up': to_set_up, 'done': done}


@reviewer_required
def manage_applications(request):
    return render(
        request, 'curation/manage_applications.html', sorted_applications()
    )


@require_POST
@reviewer_required
def decide_application(request, pk):
    application = get_object_or_404(CuratorApplication, pk=pk)
    status = request.POST.get('status')
    if status not in CuratorApplication.Status.values:
        raise Http404
    is_decision = status != CuratorApplication.Status.PENDING
    application.status = status
    application.decided_at = timezone.now() if is_decision else None
    application.decided_by = request.user if is_decision else None
    try:
        with transaction.atomic():
            application.save()
    except IntegrityError:
        messages.error(
            request,
            f'{application.member} has sent a newer application. Decide on that '
            'one first.',
        )
    return redirect('manage_applications')


@requests_required
def manage_requests(request):
    found = list(
        TaxonomicRequest.objects.filter(is_open=True)
        .prefetch_related('notices__member')
    )
    recipients = taxonomic_requests.RecipientFinder()
    for item in found:
        recipients.add_to(item)
        item.preview = item.to_email and taxonomic_requests.message(
            item, item.to_email[0], request.user.email
        )
    return render(request, 'curation/manage_requests.html', {
        'new': [item for item in found if item.is_new],
        'done': [item for item in found if not item.is_new],
    })


@require_POST
@requests_required
def decide_request(request, number):
    """Email the chosen curators, or note that no email is needed."""
    item = get_object_or_404(
        TaxonomicRequest, issue_number=number, is_open=True
    )
    Status = TaxonomicRequest.Status
    action = request.POST.get('action')
    if action == 'notify':
        send_request(request, item)
    elif action in ('dismiss', 'undo'):
        item.status = Status.DISMISSED if action == 'dismiss' else Status.NEW
        item.save(update_fields=['status'])
    else:
        raise Http404
    return redirect('manage_requests')


def send_request(request, item):
    taxonomic_requests.RecipientFinder().add_to(item)
    chosen = [
        person for person in item.to_email
        if str(person['member'].pk) in request.POST.getlist('member')
    ]
    if not chosen:
        messages.error(request, 'Choose at least one curator to email.')
        return
    sent, failed = taxonomic_requests.notify(item, chosen, request.user.email)
    if sent:
        messages.success(
            request, f'Emailed {", ".join(sent)} about #{item.issue_number}.'
        )
    if failed:
        messages.error(
            request,
            f'Could not email {", ".join(failed)} about #{item.issue_number}. '
            'Please try again later.',
        )
