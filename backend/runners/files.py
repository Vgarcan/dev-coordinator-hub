"""The files of a project, read from Office. Its server hands them over when the owner looks, as in dch_runner/files.py.

They are here only to be read: a day later they are forgotten, and the copies of the database leave them out.
"""
from base64 import b64decode
from datetime import timedelta
from io import BytesIO

from django.db.models import Q
from django.utils import timezone

from . import faces, pictures
from .models import Reading

MOST, SHOWN = 10_000, 150_000  # Files of one project, and letters of one file. The server cuts at the same place.
NAME = 600
KEPT, PATIENCE = timedelta(days=1), timedelta(seconds=60)
SOON, AGAIN = timedelta(minutes=2), timedelta(seconds=4)
WAITING = (Reading.State.ASKED, Reading.State.LOOKING)


def settle():
    """Forget what was read a day ago, or belongs to a project that is not offered any more. Close what nobody answered."""
    now = timezone.now()
    Reading.objects.filter(Q(moved__lt=now - KEPT) | Q(project__enabled=False) | Q(project__available=False)).delete()
    Reading.objects.filter(state__in=WAITING, moved__lt=now - PATIENCE).update(state=Reading.State.FAILED, problem='The server did not answer.', moved=now)


def ask(project, path=''):
    """The list of files, or one of them. The server is asked again when the project has something newer, and after a failure."""
    settle()
    now = timezone.now()
    item, made = Reading.objects.get_or_create(project=project, path=path, defaults={'known': project.commit, 'moved': now})
    old = item.state == Reading.State.DONE and item.known != project.commit or item.state == Reading.State.FAILED and item.moved < now - AGAIN
    if old and Reading.objects.filter(pk=item.pk, state=item.state).update(state=Reading.State.ASKED, known=project.commit, problem='', moved=now):
        item.refresh_from_db()
    return item


def wanted(runner):
    """Hand over one thing to read, once."""
    waiting = Reading.objects.filter(project__runner=runner, state=Reading.State.ASKED)
    if not waiting.exists():
        return None
    settle()
    item = waiting.select_related('project').order_by('moved').first()
    if not item or not Reading.objects.filter(pk=item.pk, state=Reading.State.ASKED).update(state=Reading.State.LOOKING, moved=timezone.now()):
        return None
    return {'id': item.pk, 'project': item.project.key, 'path': item.path}


def busy(runner):
    """Whether somebody is looking at files now, so that the server asks more often for a moment."""
    return Reading.objects.filter(project__runner=runner, moved__gte=timezone.now() - SOON).exists()


def names(rows, left):
    """The list, when every row is what it should be."""
    for row in rows:
        if not (isinstance(row, list) and len(row) == 3 and isinstance(row[0], str) and 0 < len(row[0]) <= NAME
                and type(row[1]) is int and 0 <= row[1] < 2**40 and row[2] in ('', 'link', 'repo', 'kept')):
            return None
    good = [row for row in rows if row[0].isprintable()]
    return {'files': good, 'left': left + len(rows) - len(good)}


def text(value):
    """What is inside a file. The server may know letters that are newer than the ones known here."""
    if not isinstance(value, str) or len(value) > SHOWN:
        return None
    return ''.join(char if char in '\n\t' or char.isprintable() else '·' for char in value)


def picture(data):
    """The picture of a project, made again here. What the file carried is left behind."""
    try:
        return pictures.clean(BytesIO(b64decode(data if isinstance(data, str) else '', validate=True)))['data']
    except (ValueError, faces.PhotoError):
        return None


def folder(rows, at=''):
    """What is directly inside a folder, folders first. Nothing when there is no such folder."""
    start, folders, found = at and at + '/', {}, []
    for path, size, kind in rows:
        if path.startswith(start):
            name, inside, _ = path[len(start):].partition('/')
            if inside:
                folders[name] = folders.get(name, 0) + 1
            else:
                found.append({'name': name, 'path': path, 'size': size, 'kind': kind})
    return ([{'name': name, 'path': start + name, 'number': number} for name, number in sorted(folders.items(), key=lambda row: row[0].lower())]
            + sorted(found, key=lambda row: row['name'].lower()))


def search(rows, words):
    """The files whose path has every word. The ones with a word in their own name come first."""
    words = words.lower().split()
    found = [{'name': path.rpartition('/')[2], 'within': path.rpartition('/')[0], 'path': path, 'size': size, 'kind': kind}
             for path, size, kind in rows if all(word in path.lower() for word in words)]
    return sorted(found, key=lambda row: (not any(word in row['name'].lower() for word in words), row['path'].lower()))


def trail(at):
    """Each folder on the way to a file, with its own path."""
    parts = at.split('/') if at else []
    return [{'name': name, 'path': '/'.join(parts[:index + 1])} for index, name in enumerate(parts)]


def target(path, link):
    """The file that a link of a document leads to inside the project, or nothing."""
    link = link.partition('#')[0].partition('?')[0]
    parts = [] if link.startswith('/') else path.split('/')[:-1]
    for part in link.split('/'):
        if part == '..':
            if not parts:
                return ''
            parts.pop()
        elif part not in ('', '.'):
            parts.append(part)
    return '/'.join(parts) if link else ''


def opening(project, path):
    """How a request about one file starts. Only for a file that is in the list, so a link cannot write anything else there."""
    listing = Reading.objects.filter(project=project, path='').first() if path else None
    return f'About {path}: ' if listing and listing.data and any(row[0] == path for row in listing.data['files']) else ''
