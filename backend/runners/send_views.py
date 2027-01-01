"""Send to GitHub what a project has and GitHub does not. Its server looks first, the owner reads it and types the phone code. See dch_runner/github.py."""
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import undo
from .confirm import SECONDS, unlocked
from .models import Project, Send
from .settings_views import note

KEPT = (Send.State.AGREED, Send.State.DOING, Send.State.DONE)  # Decided already. Nothing removes these.


@staff_member_required
@require_POST
def look(request, pk):
    """Ask the server what would go out. Nothing leaves it, so it needs no code."""
    project = get_object_or_404(Project.objects.select_related('runner'), pk=pk, enabled=True, available=True, changeable=True)
    repo = request.POST.get('repo', '')
    if repo and repo not in [row['name'] for row in project.runner.repositories] or not project.runner.repositories:
        messages.error(request, 'Choose one of the repositories on the list.')
        return redirect('runners:history', pk)
    undo.settle()
    busy = project.sends.filter(state__in=[Send.State.AGREED, Send.State.DOING]).first()
    if busy:
        messages.error(request, 'This project is being sent already. Wait until it ends.')
        return redirect('runners:send', busy.pk)
    project.sends.exclude(state__in=KEPT).delete()  # Only what was looked at and never sent.
    item = Send.objects.create(project=project, repo=repo, user=request.user.get_username(), moved=timezone.now())
    return redirect('runners:send', item.pk)


@staff_member_required
def index(request, pk):
    undo.settle()
    item = get_object_or_404(Send.objects.select_related('project__runner'), pk=pk)
    seen = item.seen if item.state == Send.State.SEEN else None
    return render(request, 'runners/send.html', {
        'item': item, 'project': item.project, 'seen': seen, 'files': [{**row, 'lines': undo.lines(row['patch'])} for row in seen['files']] if seen else [],
        'unlocked': unlocked(request), 'unlock_minutes': SECONDS // 60})


@staff_member_required
@require_POST
def confirm(request, pk):
    """The owner has read it. The server sends exactly that, or nothing if anything has moved."""
    undo.settle()
    item = get_object_or_404(Send.objects.select_related('project'), pk=pk)
    if not unlocked(request):
        messages.error(request, 'Type the code from your phone first.')
    elif item.state != Send.State.SEEN:
        messages.error(request, 'That was decided already, or it is too old. Look at it again.')
    elif item.seen['sure']:
        messages.error(request, 'It has a key or a password in it, so it cannot be sent from here.')
    elif item.seen['found'] and request.POST.get('checked') != 'on':
        messages.error(request, 'First say that you have looked at what seems to be a password.')
    elif not undo.move(item, Send.State.SEEN, Send.State.AGREED, user=request.user.get_username(), seen={**item.seen, 'checked': request.POST.get('checked') == 'on'}):
        messages.error(request, 'That was decided already, or it is too old. Look at it again.')
    else:
        note(request, f'{item.project.key}: send {item.seen["count"]} change{"" if item.seen["count"] == 1 else "s"} to {item.repo} on GitHub.')
    return redirect('runners:send', pk)


@staff_member_required
@require_POST
def drop(request, pk):
    """Send nothing."""
    item = get_object_or_404(Send, pk=pk)
    Send.objects.filter(pk=pk).exclude(state__in=KEPT).delete()
    return redirect('runners:history', item.project_id)
