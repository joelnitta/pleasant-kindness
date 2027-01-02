from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from members.access import member_required

from . import past, services, texts
from .forms import DraftForm, NewBallotForm, PastVotesForm, VoteForm
from .github import GitHubError
from .models import Ballot, Vote


@never_cache
@member_required
def ballot_list(request):
    ballots = list(
        Ballot.objects.exclude(status=Ballot.Status.DRAFT)
        .prefetch_related('proposals')
    )
    open_ballots = [b for b in ballots if b.is_open]
    for ballot in open_ballots:
        ballot.has_voted = ballot.has_vote_of(request.member)
    return render(request, 'voting/ballot_list.html', {
        'open_ballots': open_ballots,
        'upcoming': [b for b in ballots if b.is_upcoming],
        'past': [b for b in ballots if b.is_closed or b.is_finalized],
    })


@never_cache
@member_required
def ballot_detail(request, pk):
    """Vote while the ballot is open; see the result once it is finalized."""
    ballot = get_object_or_404(
        Ballot.objects.exclude(status=Ballot.Status.DRAFT), pk=pk
    )
    form = VoteForm(
        request.POST if request.method == 'POST' else None,
        ballot=ballot, member=request.member,
    )
    if request.method == 'POST' and form.is_valid():
        try:
            services.record_votes(ballot, request.member, form.choices())
        except services.BallotError as error:
            messages.error(request, error)
        else:
            messages.success(
                request,
                'Your vote has been saved. You can change it until '
                f'{ballot.deadline}.',
            )
        return redirect('ballot_detail', pk=ballot.pk)
    context = {'ballot': ballot, 'form': form}
    if ballot.is_finalized:
        context['proposals'] = with_own_votes(ballot, request.member)
    return render(request, 'voting/ballot_detail.html', context)


def with_own_votes(ballot, member):
    """The proposals, each with the vote of this member only."""
    own = {
        vote.proposal_id: vote.get_choice_display()
        for vote in Vote.objects.filter(member=member, proposal__ballot=ballot)
    }
    proposals = list(ballot.proposals.all())
    for proposal in proposals:
        proposal.own_vote = own.get(proposal.pk, 'No vote')
    return proposals


def ballot_manager_required(view):
    permitted = permission_required(
        ['voting.add_ballot', 'voting.change_ballot'], raise_exception=True
    )
    return login_required(permitted(view))


@never_cache
@ballot_manager_required
@permission_required('members.change_member', raise_exception=True)
def import_votes(request):
    """Add ballots from before this site. Shows who can't be matched."""
    posted = request.method == 'POST'
    form = PastVotesForm(
        request.POST if posted else None, request.FILES if posted else None
    )
    context = {'form': form}
    if posted and form.is_valid():
        context['plan'] = plan = past.build_plan(form.cleaned_data['file'])
        if 'save' in request.POST and not plan.errors:
            past.apply_plan(plan)
            context['saved'] = True
        context['form'] = PastVotesForm()
    return render(request, 'voting/import_votes.html', context)


@ballot_manager_required
def manage_ballots(request):
    form = NewBallotForm(request.POST if 'month' in request.POST else None)
    if request.method == 'POST':
        try:
            if 'test' in request.POST:
                ballot = services.create_test_ballot()
                return redirect('manage_ballot', pk=ballot.pk)
            if form.is_valid():
                ballot = services.create_ballot(**form.cleaned_data)
                return redirect('manage_ballot', pk=ballot.pk)
        except (services.BallotError, GitHubError) as error:
            messages.error(request, error)
            return redirect('manage_ballots')
    return render(request, 'voting/manage_ballots.html', {
        'form': form, 'ballots': Ballot.objects.all(),
    })


@ballot_manager_required
def manage_ballot(request, pk):
    ballot = get_object_or_404(Ballot, pk=pk)
    form = None
    if request.method == 'POST':
        with transaction.atomic():
            # Locked, so it can't be published while this is being saved.
            ballot = get_object_or_404(
                Ballot.objects.select_for_update(), pk=pk
            )
            if not ballot.is_draft:
                messages.error(request, 'Only a draft can be edited.')
                return redirect('manage_ballot', pk=pk)
            form = DraftForm(request.POST, instance=ballot)
            if form.is_valid():
                form.save()
                for proposal in form.cleaned_data['remove']:
                    proposal.delete()
                messages.success(request, 'Draft saved.')
                return redirect('manage_ballot', pk=pk)
    elif ballot.is_draft:
        form = DraftForm(instance=ballot)

    context = {'ballot': ballot, 'form': form}
    if not ballot.is_draft:
        url = request.build_absolute_uri(
            reverse('ballot_detail', args=[ballot.pk])
        )
        # Only the number of voters is shown, never who voted or how.
        context['voters'] = ballot.count_voters()
        context['announcement'] = texts.announcement(ballot, url)
    if ballot.is_finalized:
        context['result_email'] = texts.result_email(ballot)
        context['comments'] = [
            (p, texts.github_comment(p))
            for p in ballot.proposals.select_related('ballot')
        ]
    return render(request, 'voting/manage_ballot.html', context)


ACTIONS = {
    'publish': (services.publish, 'The ballot is published.'),
    'unpublish': (services.unpublish, 'The ballot is a draft again.'),
    'close': (services.close_test_ballot, 'The test ballot is closed.'),
    'finalize': (services.finalize, 'The votes are counted.'),
    'delete': (services.delete_ballot, 'The ballot is deleted.'),
}


@require_POST
@ballot_manager_required
def ballot_action(request, pk, action):
    if action not in ACTIONS:
        raise Http404
    ballot = get_object_or_404(Ballot, pk=pk)
    change, message = ACTIONS[action]
    try:
        change(ballot)
    except services.BallotError as error:
        messages.error(request, error)
    else:
        messages.success(request, message)
        if action == 'delete':
            return redirect('manage_ballots')
    return redirect('manage_ballot', pk=pk)
