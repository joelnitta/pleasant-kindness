import os

import markdown2
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

from backups.models import BackupRecord
from curation.applications import REVIEW_PERMISSION
from curation.models import Curator, CuratorApplication, TaxonomicRequest
from curation.taxonomic_requests import PERMISSION as REQUEST_PERMISSION
from curation.views import genera_of, sorted_applications
from members.access import get_active_member
from members.models import Member
from voting.models import Ballot


@never_cache
def index(request):
    """A welcome page for visitors; for members, what needs their attention."""
    if request.user.is_authenticated:
        return render(request, "index.html", home_context(request.user))
    md_path = os.path.join(
        settings.BASE_DIR, "myapp", "content", "index.md"
    )
    with open(md_path, "r", encoding="utf-8") as f:
        content = markdown2.markdown(f.read())
    return render(request, "index.html", {"content": content})


def home_context(user):
    member = get_active_member(user)
    context = {"member": member}
    ballots = list(Ballot.objects.exclude(status=Ballot.Status.DRAFT))
    if member:
        context["open_ballots"] = [b for b in ballots if b.is_open]
        for ballot in context["open_ballots"]:
            ballot.has_voted = ballot.has_vote_of(member)
        context["upcoming"] = [b for b in ballots if b.is_upcoming]
        results = [b for b in ballots if b.is_finalized and not b.is_test]
        if results:
            context["latest_result"] = results[0]
            context["proposals"] = results[0].proposals.count()
            context["passed"] = results[0].passed
        curator = member.orcid and Curator.objects.filter(
            orcid=member.orcid
        ).first()
        if curator:
            context["genera"] = genera_of(curator)
            context["new"] = sum(row["new"] for row in context["genera"])
            context["total"] = sum(row["total"] for row in context["genera"])
    if user.has_perms(["voting.add_ballot", "voting.change_ballot"]):
        context["to_finalize"] = [b for b in ballots if b.is_closed]
    if user.has_perm(REVIEW_PERMISSION):
        context["applications"] = CuratorApplication.objects.filter(
            status=CuratorApplication.Status.PENDING
        ).count()
    if user.has_perm(REQUEST_PERMISSION):
        context["requests"] = new_requests().count()
    return context


def new_requests():
    return TaxonomicRequest.objects.filter(
        is_open=True, status=TaxonomicRequest.Status.NEW
    )


def about(request):
    md_path = os.path.join(
        settings.BASE_DIR, "myapp", "content", "about.md"
    )
    with open(md_path, "r", encoding="utf-8") as f:
        content = markdown2.markdown(f.read())
    return render(request, "about.html", {"content": content})


def health_check(request):
    return JsonResponse({"status": "ok"})


def members(request):
    """The old address of the members' home page."""
    return redirect("index")


@login_required
def staff_dashboard(request):
    if not request.user.is_staff:
        return HttpResponseForbidden("Staff access required.")
    members = Member.objects.filter(is_active=True)
    context = {
        "active": members.count(),
        "with_account": members.filter(user__isnull=False).count(),
        "last_backup": BackupRecord.objects.first(),
        "ballots": Ballot.objects.exclude(status=Ballot.Status.FINALIZED),
    }
    if request.user.has_perm(REVIEW_PERMISSION):
        context.update(sorted_applications())
    if request.user.has_perm(REQUEST_PERMISSION):
        context["requests"] = new_requests()
    return render(request, "staff_dashboard.html", context)
