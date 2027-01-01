from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.shortcuts import redirect, render

from .forms import MemberUploadForm
from .importer import apply_plan, build_plan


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
