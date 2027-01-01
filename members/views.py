from allauth.account.internal.flows.email_verification import (
    send_verification_email_to_address,
)
from allauth.account.models import EmailAddress
from allauth.core import ratelimit
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from .access import member_required
from .forms import DetailsForm, EmailForm, LeaderboardForm, MemberUploadForm
from .importer import apply_plan, build_plan
from .models import Member


@login_required
@permission_required(
    ['members.add_member', 'members.change_member'], raise_exception=True
)
def import_members(request):
    """Upload a CSV, show what would change, then save once confirmed."""
    form = MemberUploadForm()
    context = {}

    if request.method == 'POST' and 'confirm' in request.POST:
        # Compare again: the database may have changed since the preview.
        text = request.POST.get('csv_text', '')
        plan = build_plan(text)
        if plan.can_apply:
            apply_plan(plan)
            messages.success(
                request,
                f'Import finished: {len(plan.added)} added, '
                f'{len(plan.changed)} changed.',
            )
            return redirect('import_members')
        context = {'plan': plan, 'csv_text': text}
    elif request.method == 'POST':
        form = MemberUploadForm(request.POST, request.FILES)
        if form.is_valid():
            text = form.cleaned_data['file']
            context = {'plan': build_plan(text), 'csv_text': text}

    return render(
        request, 'members/import_members.html', {'form': form, **context}
    )


@never_cache
@member_required
def settings(request):
    """Members edit their own details, leaderboard setting and login address."""
    member = request.member
    action = request.POST.get('save')
    # A separate copy, so that invalid details are not shown as saved.
    details_form = DetailsForm(
        request.POST if action == 'details' else None,
        instance=Member.objects.get(pk=member.pk),
    )
    email_form = EmailForm(
        request.POST if action == 'email' else None, member=member
    )
    leaderboard_form = LeaderboardForm(
        request.POST if action == 'leaderboard' else None,
        instance=Member.objects.get(pk=member.pk),
    )
    pending = EmailAddress.objects.get_new(request.user)

    if action == 'details' and details_form.is_valid():
        details_form.instance.details_edited_at = timezone.now()
        details_form.save()
        messages.success(request, 'Your details have been saved.')
        if details_form.github_unchecked:
            messages.warning(
                request,
                'GitHub did not answer, so we could not check your GitHub '
                'username. Please make sure that it is spelled correctly.',
            )
        return redirect('settings')
    if action == 'leaderboard' and leaderboard_form.is_valid():
        leaderboard_form.save()
        messages.success(request, 'Your leaderboard setting has been saved.')
        return redirect('settings')
    if action == 'cancel':
        if pending:
            pending.remove()
            messages.success(request, 'Your email address stays the same.')
        return redirect('settings')
    if action == 'email':
        # Also limits guesses of the password.
        limited = ratelimit.consume_or_429(
            request, action='manage_email', user=request.user
        )
        if limited:
            return limited
        if email_form.is_valid():
            change_email(request, pending, email_form.cleaned_data['email'])
            return redirect('settings')

    countries = Member.objects.exclude(country='').order_by('country')
    return render(request, 'members/settings.html', {
        'details_form': details_form,
        'email_form': email_form,
        'leaderboard_form': leaderboard_form,
        'pending': pending,
        'countries': countries.values_list('country', flat=True).distinct(),
    })


def change_email(request, pending, email):
    """Send a link to the new address. allauth switches once it is opened."""
    is_repeat = pending is not None and pending.email == email
    address = pending if is_repeat else EmailAddress.objects.add_new_email(
        request, request.user, email, send_verification=False
    )
    if not send_verification_email_to_address(request, address):
        if not is_repeat:
            address.remove()
        messages.error(
            request,
            'We sent an email to this address a moment ago. Please wait a few '
            'minutes before you try again.',
        )
