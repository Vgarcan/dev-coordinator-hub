"""Undo a change of a project, or put its files as they were at one point. No AI, no network and no tests are run.

Nothing leaves the history: going back is one more change, so it can be undone too. Office only names a change that
Git already has. First it asks to look, which touches nothing. Then it asks to do exactly what was seen: if the
project has moved in between, nothing happens.
"""
from hashlib import sha256
import os
import re
import subprocess
import time

from . import projects
from .agent import plain

FILES, PATCH, PATCHES = 150, 8_000, 50_000  # Office takes half a megabyte at most.
HALF_DONE = ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'BISECT_LOG', 'rebase-merge', 'rebase-apply')
AGAIN = 'The project has changed since you looked. Look at it again.'


class UndoError(Exception):
    """Something the owner can understand. Nothing was changed, unless it says so."""


def _run(path, *args, allowed=(0,), given=None, index=None):
    """Run git without hooks. Unlike projects.git, a failure is never taken for an empty answer."""
    env = {**os.environ, **projects.GIT_ENV, **({'GIT_INDEX_FILE': str(index)} if index else {})}
    try:
        result = subprocess.run([*projects.GIT, '--literal-pathspecs', '-C', str(path), *args], env=env, capture_output=True, timeout=120,
                                **({'input': given} if given is not None else {'stdin': subprocess.DEVNULL}))
    except subprocess.TimeoutExpired:
        raise UndoError('Git took too long.') from None
    except OSError as error:
        raise UndoError(f'Git could not start: {error.strerror}.') from None
    if result.returncode not in allowed:
        raise UndoError(f'Git could not do it: {plain(os.fsdecode(result.stderr), 200)}')
    return result.returncode, os.fsdecode(result.stdout)


def _line(path, *args):
    return _run(path, *args)[1].strip()


def _list(path, *args, **more):
    return [item for item in _run(path, *args, **more)[1].split('\0') if item]


def own(project):
    """Whether the folder is a whole repository by itself. A worktree would change the branches of another one."""
    folder = project.path / '.git'
    return (folder.is_dir() and not folder.is_symlink()
            and projects.git(project.path, 'rev-parse', '--show-toplevel') == str(project.path)
            and projects.git(project.path, 'rev-parse', '--absolute-git-dir') == str(folder))


def _ready(path):
    if _run(path, 'symbolic-ref', '-q', 'HEAD', allowed=(0, 1))[0]:
        raise UndoError('The project is not on any branch now. Solve it in its folder first.')
    if any((path / '.git' / name).exists() for name in HALF_DONE) or _list(path, 'ls-files', '-u', '-z'):
        raise UndoError('Git has something half done in that folder, such as a merge. Finish it there first.')


def _wanted(path, kind, commit, head):
    """The files as they would be, kept in Git without touching the folder."""
    if not re.fullmatch(r'[0-9a-f]{40,64}', commit) or _run(path, 'merge-base', '--is-ancestor', commit, head, allowed=(0, 1, 128))[0]:
        raise UndoError('That change is not in the branch in use.')
    if kind == 'point':
        return _line(path, 'rev-parse', '--verify', f'{commit}^{{tree}}')
    if kind != 'one':
        raise UndoError('Office asked for something this runner does not accept.')
    parents = _line(path, 'rev-list', '--parents', '-n', '1', commit).split()[1:]
    if not parents:
        raise UndoError('It is the first change of the project. There is nothing before it.')
    code, text = _run(path, 'merge-tree', '--write-tree', '--no-messages', '--name-only', '-z', f'--merge-base={commit}', head, parents[0], allowed=(0, 1, 129))
    if code == 129:
        raise UndoError('To undo one change, this server needs Git 2.40 or later.')
    tree, *names = [item for item in text.split('\0') if item]
    if code:
        found = list(dict.fromkeys(names))
        raise UndoError(f'Later changes touch the same lines of {plain(", ".join(found[:3]), 120)}{" and more" if len(found) > 3 else ""}. '
                        'Undo those first, or return to an earlier point.')
    return tree


def _changes(path, head, tree):
    """Each file that would change: its name, what happens to it and how many lines."""
    parts, rows = _list(path, 'diff-tree', '-r', '-z', '--no-renames', '--raw', head, tree), {}
    for about, name in zip(parts[::2], parts[1::2]):
        old, new, _, _, state = about.lstrip(':').split(' ')
        if '160000' in (old, new):
            raise UndoError(f'{plain(name, 80)} is another repository inside this one. Do it in its folder.')
        rows[name] = {'state': {'A': 'new', 'D': 'gone'}.get(state[:1], 'changed'), 'added': 0, 'removed': 0, 'binary': False}
    for line in _list(path, 'diff-tree', '-r', '-z', '--no-renames', '--numstat', head, tree):
        added, removed, name = line.split('\t', 2)
        rows[name].update({'binary': True} if added == '-' else {'added': int(added), 'removed': int(removed)})
    if rows:
        told = _list(path, 'check-attr', '-z', '--stdin', 'filter', given=b'\0'.join(map(os.fsencode, rows)) + b'\0')
        if any(value not in ('unspecified', 'unset') for value in told[2::3]):
            raise UndoError('Some of those files pass through another program, such as Git LFS. Do it in the folder of the project.')
    return rows


def _unsaved(path):
    """Everything that differs from the last change, and which of it Git does not follow yet."""
    lines = _list(path, 'status', '--porcelain=v1', '-z', '--untracked-files=all', '--no-renames')
    return {line[3:] for line in lines}, {line[3:] for line in lines if line.startswith('??')}


def _in_the_way(path, rows, loose):
    """A file that Git ignores, such as .env, cannot be saved first. So it is never written over."""
    tracked = set(_list(path, 'ls-files', '-z'))
    for name, row in rows.items():
        spot = path / name
        if row['state'] != 'gone' and any(os.path.lexists(item) and (item.is_symlink() or not item.is_dir()) for item in list(spot.parents)[:name.count('/')]):
            raise UndoError(f'Something else is where {plain(name, 120)} would go. Move it first.')
        if name not in tracked and name not in loose and os.path.lexists(spot):
            raise UndoError(f'{plain(name, 120)} is now a file that Git does not keep, and this would write over it. Move it first.')


def _patches(path, head, tree, rows):
    left, found = PATCHES, {}
    for name in list(rows)[:FILES]:
        if left <= 0 or rows[name]['binary']:
            continue
        text = _run(path, 'diff', '--no-ext-diff', '--no-textconv', '--no-color', '--no-renames', head, tree, '--', name)[1]
        text = text[start:] if (start := text.find('\n@@') + 1) else ''
        text = ''.join(char if char in '\n\t' or char.isprintable() else '·' for char in text)
        found[name] = text[:min(PATCH, left)]
        left -= len(found[name])
    return found


def _seen(path, kind, commit):
    head = _line(path, 'rev-parse', '--verify', 'HEAD^{commit}')
    _ready(path)
    tree = _wanted(path, kind, commit, head)
    rows = _changes(path, head, tree)
    if not rows:
        raise UndoError('Nothing would change: the files are already like that.')
    unsaved, loose = _unsaved(path)
    _in_the_way(path, rows, loose)
    clash = sorted(unsaved & set(rows))
    return head, tree, rows, unsaved, clash, sha256('\0'.join([kind, commit, head, tree, *clash]).encode('utf-8', 'surrogateescape')).hexdigest()


def look(project, kind, commit):
    """What would change, for the owner to read before deciding. It touches nothing."""
    head, tree, rows, unsaved, clash, mark = _seen(project.path, kind, commit)
    patches = _patches(project.path, head, tree, rows)
    return {'mark': mark, 'branch': plain(_line(project.path, 'branch', '--show-current'), 200), 'unsaved': len(unsaved), 'more': max(0, len(rows) - FILES),
            'files': [{'path': plain(name, 200), **row, 'clash': name in clash, 'patch': patches.get(name, '')} for name, row in list(rows.items())[:FILES]]}


def _commit(path, tree, parent, message):
    who = [] if projects.git(path, 'config', 'user.email') else ['-c', 'user.name=Dev Office', '-c', 'user.email=office@localhost']
    return _line(path, *who, 'commit-tree', tree, '-p', parent, '-m', message)


def _save(path, head):
    """Keep in a branch of its own everything that was not in Git yet. The folder stays as it is."""
    now, index = time.strftime('%Y-%m-%d-%H%M%S'), path / '.git' / 'dch-saved-index'
    try:
        # What was prepared for the next change may differ from what the file says now, so both are kept.
        ready, kept = _line(path, 'write-tree'), head
        if (path / '.git/index').exists():
            index.write_bytes((path / '.git/index').read_bytes())
        _run(path, 'add', '-A', index=index)
        tree = _run(path, 'write-tree', index=index)[1].strip()
        if ready not in (tree, _line(path, 'rev-parse', f'{head}^{{tree}}')):
            kept = _commit(path, ready, head, 'Saved by Dev Office: what was prepared for the next change')
        kept = _commit(path, tree, kept, 'Saved by Dev Office before going back')
    except OSError as error:
        raise UndoError(f'The work that is not in Git could not be saved first: {error.strerror}.') from None
    finally:
        index.unlink(missing_ok=True)
    _run(path, 'update-ref', f'refs/heads/saved/{now}', kept, '0' * len(kept))
    return f'saved/{now}'


def _message(path, kind, commit):
    subject = plain(_line(path, 'log', '-1', '--no-show-signature', '--format=%s', commit), 150) or commit[:8]
    if kind == 'point':
        return f'Return to: {subject}\n\nThe files are as they were in {commit}.\nNothing left the history. Asked from Dev Office.'
    for before, after in (('Undo: ', 'Bring back: '), ('Bring back: ', 'Undo: ')):
        if subject.startswith(before):
            return f'{after}{subject.removeprefix(before)}\n\nIt undoes {commit}. Asked from Dev Office.'
    return f'Undo: {subject}\n\nIt undoes {commit}. Asked from Dev Office.'


def do(project, kind, commit, mark):
    """Add the change that goes back. Returns it, and the branch with the work that was not in Git, if there was any."""
    path = project.path
    head, tree, rows, unsaved, clash, now = _seen(path, kind, commit)
    if now != mark:
        raise UndoError(AGAIN)
    saved = _save(path, head) if unsaved else ''
    made = _commit(path, tree, head, _message(path, kind, commit))
    try:
        if clash:
            # Their text is in the saved branch. The folder takes the last committed one, and from there the new one.
            known = set(_list(path, 'ls-tree', '-r', '-z', '--name-only', head))
            tracked = set(_list(path, 'ls-files', '-z'))
            if both := [name for name in clash if name in known or name in tracked]:
                _run(path, 'restore', '--source', head, '--staged', '--worktree', '--', *both)
            for name in set(clash) - set(both):
                (path / name).unlink(missing_ok=True)
        _run(path, 'update-index', '-q', '--refresh', allowed=(0, 1))
        _run(path, 'read-tree', '-m', '-u', head, made)  # It stops by itself before writing over anything that is not in Git.
        try:
            _run(path, 'update-ref', '-m', 'Dev Office: go back', 'HEAD', made, head)
        except UndoError:
            _run(path, 'read-tree', '-m', '-u', made, head)
            raise
    except (UndoError, OSError) as error:
        if clash:
            kept = set(_list(path, 'ls-tree', '-r', '-z', '--name-only', saved))
            if back := [name for name in clash if name in kept]:
                _run(path, 'restore', '--source', saved, '--worktree', '--', *back)
            for name in set(clash) - set(back):
                (path / name).unlink(missing_ok=True)  # It had been deleted.
        raise UndoError(plain(error, 200) + (f' What was not in Git is also in the branch {saved}.' if saved else '')) from None
    return {'commit': made, 'saved': saved}


def attend(project, order):
    """Look, or do what was seen. Returns what Office has to know."""
    try:
        kind, commit, mark = (order.get(key) if isinstance(order.get(key), str) else '' for key in ('kind', 'commit', 'mark'))
        if order.get('do') is True:
            return {'done': do(project, kind, commit, mark)}
        return {'seen': look(project, kind, commit)}
    except UndoError as error:
        return {'error': plain(error)}
