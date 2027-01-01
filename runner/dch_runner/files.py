"""The files of a project, for the owner to read from Office. Nothing is changed, no AI is used and no program of the project is run.

Only what the last change in Git holds: nothing that Git ignores, and nothing that is not saved yet. Office names a file
and this host looks for it in that list, so a name never becomes a path of this computer and links are not followed.
"""
from base64 import b64encode
import json
import os
import re
import subprocess

from . import leaks, projects
from .undo import UndoError

MOST, NAMES, NAME = 10_000, 1_500_000, 600  # Files of one project, bytes of all their names, and letters of one.
READ, SHOWN = 1_000_000, 150_000  # What is read of a file to look for passwords, and what Office gets of it.
PICTURES, PICTURE = re.compile(r'(?i)\.(?:png|jpe?g|webp)$'), 1_500_000
KINDS = {'120000': 'link', '160000': 'repo'}


def _git(path, *args, most=None):
    """What Git answers, as bytes. With ``most``, only its start: the rest of a huge file is never read."""
    try:
        with subprocess.Popen([*projects.GIT, '-C', str(path), *args], env=projects.env(), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            try:
                if most is not None:
                    return process.stdout.read(most)
                found, _ = process.communicate(timeout=60)
            finally:
                if process.poll() is None:
                    process.kill()
    except (OSError, subprocess.TimeoutExpired):
        raise UndoError('Git could not read the project.') from None
    if process.returncode:
        raise UndoError('Git could not read the project.')
    return found


def _listed(path, commit):
    """Every file of a change: its version in Git, its size and what it is."""
    found = {}
    for row in _git(path, 'ls-tree', '-r', '-z', '--long', '--full-tree', commit).split(b'\0')[:-1]:
        about, _, name = row.partition(b'\t')
        mode, _, blob, size = about.decode().split()
        found[os.fsdecode(name)] = blob, int(size) if size.isdigit() else 0, KINDS.get(mode, '')
    return found


def _last(path):
    commit = projects.git(path, 'rev-parse', '--verify', 'HEAD^{commit}')
    if not commit:
        raise UndoError('Nothing is saved in Git yet.')
    return commit


def _plain(name):
    """A name that Office can show and send back exactly as it is."""
    return len(name) <= NAME and name.isprintable()


def _kept(name):
    return bool(leaks.NAMES.search(name))


def listing(project):
    """The names of all the files. What does not fit or cannot be shown is counted, so nobody takes the list for complete."""
    commit = _last(project.path)
    found, room, left = [], NAMES, 0
    for name, (_, size, kind) in _listed(project.path, commit).items():
        if _plain(name):
            room -= len(json.dumps(name)) + 20
        if not _plain(name) or room < 0 or len(found) == MOST:
            left += 1
            continue
        found.append([name, size, kind or ('kept' if _kept(name) else '')])
    return {'commit': commit, 'files': found, 'left': left}


def _words(data):
    """The text of a file, or nothing when it is not text."""
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return data[:len(data) // 2 * 2].decode('utf-16', 'replace')
    if b'\0' in data[:8000]:
        return None
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError as error:
        if len(data) == READ and error.start >= READ - 4:
            return data[:error.start].decode('utf-8-sig')  # Only the last letter is cut in half.
        return data.decode('cp1252', 'replace')  # Older files of Windows.


def _seen(char):
    """A letter as the owner has to read it: what is invisible, or turns the text around, is written out."""
    return char if char in '\n\t' or char.isprintable() else ' ' if char.isspace() else f'\\u{ord(char):04x}'


def one(project, name):
    """What is inside one file, without what looks like a password or a key."""
    commit = _last(project.path)
    blob, size, kind = _listed(project.path, commit).get(name, (None, 0, ''))
    if not blob or not _plain(name):
        raise UndoError('It is not in the last change saved in Git any more.')
    about = {'commit': commit, 'size': size, 'text': '', 'cut': False, 'hidden': False}
    if kind == 'repo':
        raise UndoError('It is another repository inside this one.')
    if not kind and _kept(name):
        return {**about, 'kind': 'kept'}
    if PICTURES.search(name) and not kind:
        if size > PICTURE:
            return {**about, 'kind': 'large'}
        return {**about, 'kind': 'picture', 'data': b64encode(_git(project.path, 'cat-file', 'blob', blob)).decode()}
    data = _git(project.path, 'cat-file', 'blob', blob, most=READ)
    if len(data) != min(size, READ):
        raise UndoError('Git does not have that file here.')
    text = _words(data)
    if text is None:
        return {**about, 'kind': 'other'}
    text = text.replace('\r\n', '\n')
    clean = leaks.hide(text, name)  # Before cutting: half a password would not be known as one.
    if text and not clean:
        return {**about, 'kind': 'kept'}
    shown = ''.join(map(_seen, clean))
    cut = len(shown) > SHOWN
    if cut:
        shown = shown[:shown.rfind('\n', 0, SHOWN) + 1] or shown[:SHOWN]
    return {**about, 'kind': kind or 'text', 'text': shown, 'cut': cut or size > READ, 'hidden': clean != text}


def attend(project, order):
    """Answer what Office asks: the list, or one file of it."""
    name = order.get('path')
    try:
        if not isinstance(name, str):
            raise UndoError('Office asked for something this runner does not accept.')
        return one(project, name) if name else listing(project)
    except UndoError as error:
        return {'error': str(error)}
