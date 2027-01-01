"""Going back in a project, or sending it to GitHub: first its server says what would happen, then the owner decides.
See dch_runner/undo.py and dch_runner/github.py.

Each request is handed over once. One that gets no answer is closed, so an old decision never runs hours later.
"""
import re
from datetime import timedelta

from django.utils import timezone

from .models import Send, Undo

PATIENCE, TO_DECIDE = {Undo: timedelta(minutes=10), Send: timedelta(minutes=20)}, timedelta(days=1)
SILENCE = {  # Both go through the same states.
    Undo.State.ASKED: 'The server did not answer. Nothing was changed.',
    Undo.State.LOOKING: 'The server did not answer. Nothing was changed.',
    Undo.State.AGREED: 'The server did not answer in time. Nothing was changed.',
    Undo.State.DOING: 'The server did not say how it went. Look at the history before you try again.',
    Undo.State.SEEN: 'You did not decide in a day. Nothing was changed, and the lines are not kept here.',
}


def settle():
    """Close what nobody answered. The lines of a project stay here only while the owner decides."""
    for kind, patience in PATIENCE.items():
        for state, words in SILENCE.items():
            limit = timezone.now() - (TO_DECIDE if state == Undo.State.SEEN else patience)
            kind.objects.filter(state=state, moved__lt=limit).update(
                state=kind.State.FAILED, problem=words.replace('was changed', 'was sent') if kind == Send else words, seen=None)


def move(item, before, after, **values):
    """Only one of two requests at the same time can move it."""
    return bool(type(item).objects.filter(pk=item.pk, state=before).update(state=after, moved=timezone.now(), **values))


def wanted(runner, kind=Undo):
    """Hand over one thing to look at or to do, once."""
    waiting = kind.objects.filter(project__runner=runner, state__in=[Undo.State.ASKED, Undo.State.AGREED])
    if not waiting.exists():
        return None
    settle()
    item = waiting.select_related('project').order_by('moved').first()
    if not item:
        return None
    doing = item.state == Undo.State.AGREED
    if not (item.project.enabled and item.project.available and item.project.changeable):
        move(item, item.state, Undo.State.FAILED, problem=f'This project cannot be {"sent" if kind == Send else "changed"} from here any more.', seen=None)
        return None
    if not move(item, item.state, Undo.State.DOING if doing else Undo.State.LOOKING):
        return None
    return {'id': item.pk, 'project': item.project.key, 'do': doing, 'mark': item.seen['mark'] if doing else '',
            **({'repo': item.repo, 'checked': doing and item.seen.get('checked') is True} if kind == Send else {'kind': item.kind, 'commit': item.commit})}


def walk(data, start):
    """The known changes that one carries: itself and everything before it."""
    parents, found, left = {row['id']: row['parents'] for row in data['commits']}, set(), [start]
    while left:
        item = left.pop()
        if item in parents and item not in found:
            found.add(item)
            left += parents[item]
    return found


def places(data):
    """The changes of the branch in use, and which one is the last."""
    tip = next((row['commit'] for row in data['branches'] if row['here'] and row['name'] == data['branch']), '')
    return tip, walk(data, tip)


def lines(patch):
    return [{'kind': {'+': 'add', '-': 'cut', '@': 'at'}.get(line[:1], ''), 'text': line} for line in patch.splitlines()]


def valid(commit):
    return bool(re.fullmatch(r'[0-9a-f]{40,64}', commit))
