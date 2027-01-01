from functools import wraps

from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from .models import Member


def get_active_member(user):
    """The active member linked to this account, or None."""
    if not user.is_authenticated:
        return None
    return Member.objects.filter(user=user, is_active=True).first()


def display_name(user):
    member = Member.objects.filter(user=user).first()
    return str(member) if member else user.email or user.get_username()


def member_required(view):
    """Allow active members only. Sets request.member for the view."""

    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        request.member = get_active_member(request.user)
        if request.member is None:
            return render(request, 'members/not_a_member.html', status=403)
        return view(request, *args, **kwargs)

    return wrapper
