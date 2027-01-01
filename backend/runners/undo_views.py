"""Undo a change of a project, or return to an earlier point. Nothing is done until the owner has seen it and typed the phone code."""
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import undo
from .confirm import SECONDS, unlocked
from .git_history import when
from .models import Project, Undo
from .settings_views import note

KEPT = (Undo.State.AGREED, Undo.State.DOING, Undo.State.DONE)  # Decided already. Nothing removes these.


def find(pk, commit):
    """A change of the branch in use, as the server last showed it."""
    project = get_object_or_404(Project.objects.select_related('runner', 'history'), pk=pk, enabled=True, available=True, changeable=True)
    data = getattr(project, 'history', None) and project.history.data
    tip, mine = undo.places(data) if data else ('', set())
    if commit not in mine:
        raise Http404
    row = next(row for row in data['commits'] if row['id'] == commit)
    return project, {**row, 'at': when(row), 'last': commit == tip, 'first': not row['parents'], 'merge': len(row['parents']) > 1,
                     'later': len(mine - undo.walk(data, commit)), 'branch': data['branch']}


@staff_member_required
def change(request, pk, commit):
    """One change, and the two ways of going back from it."""
    project, row = find(pk, commit)
    return render(request, 'runners/change.html', {'project': project, 'row': row})


@staff_member_required
@require_POST
def look(request, pk, commit):
    """Ask the server what would change. It touches nothing, so it needs no code."""
    project, row = find(pk, commit)
    kind = request.POST.get('kind')
    if kind not in Undo.Kind.values or (row['first'] if kind == Undo.Kind.ONE else row['last']):
        messages.error(request, 'That cannot be done with this change.')
        return redirect('runners:change', pk, commit)
    undo.settle()
    busy = project.undos.filter(state__in=[Undo.State.AGREED, Undo.State.DOING]).first()
    if busy:
        messages.error(request, 'This project is going back already. Wait until it ends.')
        return redirect('runners:undo', busy.pk)
    project.undos.exclude(state__in=KEPT).delete()  # Only what was looked at and never done.
    item = Undo.objects.create(project=project, kind=kind, commit=commit, subject=row['subject'], user=request.user.get_username(), moved=timezone.now())
    return redirect('runners:undo', item.pk)


@staff_member_required
def index(request, pk):
    undo.settle()
    item = get_object_or_404(Undo.objects.select_related('project__runner'), pk=pk)
    files = [{**row, 'lines': undo.lines(row['patch'])} for row in item.seen['files']] if item.seen and item.state == Undo.State.SEEN else []
    return render(request, 'runners/undo.html', {
        'item': item, 'project': item.project, 'files': files, 'clash': sum(row['clash'] for row in files),
        'unlocked': unlocked(request), 'unlock_minutes': SECONDS // 60})


@staff_member_required
@require_POST
def confirm(request, pk):
    """The owner has read it. The server does exactly that, or nothing if the project has moved."""
    undo.settle()
    item = get_object_or_404(Undo.objects.select_related('project'), pk=pk)
    if not unlocked(request):
        messages.error(request, 'Type the code from your phone first.')
    elif not undo.move(item, Undo.State.SEEN, Undo.State.AGREED, user=request.user.get_username()):
        messages.error(request, 'That was decided already, or it is too old. Look at it again.')
    else:
        note(request, f'{item.project.key}: {"undo" if item.kind == Undo.Kind.ONE else "return to"} “{item.subject[:150]}” ({item.commit[:7]}).')
    return redirect('runners:undo', pk)


@staff_member_required
@require_POST
def drop(request, pk):
    """Leave the project as it is."""
    item = get_object_or_404(Undo, pk=pk)
    Undo.objects.filter(pk=pk).exclude(state__in=KEPT).delete()
    return redirect('runners:history', item.project_id)
