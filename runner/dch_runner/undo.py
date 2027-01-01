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
NAME = 400
HALF_DONE = ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'BISECT_LOG', 'rebase-merge', 'rebase-apply')
AGAIN = 'The project has changed since you looked. Look at it again.'


class UndoError(Exception):
    """Something the owner can understand. Nothing was changed, unless it says so."""


def run(path, *args, allowed=(0,), given=None, index=None):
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


def line(path, *args):
    return run(path, *args)[1].strip()


def listed(path, *args, **more):
    return [item for item in run(path, *args, **more)[1].split('\0') if item]


def named(name):
    """A path as the owner has to read it: nothing invisible, nothing that looks like another one, and never cut."""
    shown = ''.join(char if char.isprintable() else f'\\x{ord(char):02x}' for char in name)
    shown = re.sub(r'(?<=[ /]) | (?=[ /])|^ | $', '␣', shown)
    if len(shown) > NAME:
        raise UndoError(f'The name of a file is too long to show: {plain(name, 80)}')
    return shown


def own(project):
    """Whether the folder is a whole repository by itself. A worktree would change the branches of another one."""
    folder = project.path / '.git'
    return (folder.is_dir() and not folder.is_symlink()
            and projects.git(project.path, 'rev-parse', '--show-toplevel') == str(project.path)
            and projects.git(project.path, 'rev-parse', '--absolute-git-dir') == str(folder))


def ready(path):
    if run(path, 'symbolic-ref', '-q', 'HEAD', allowed=(0, 1))[0]:
        raise UndoError('The project is not on any branch now. Solve it in its folder first.')
    if any((path / '.git' / name).exists() for name in HALF_DONE) or listed(path, 'ls-files', '-u', '-z'):
        raise UndoError('Git has something half done in that folder, such as a merge. Finish it there first.')


def _wanted(path, kind, commit, head):
    """The files as they would be, kept in Git without touching the folder."""
    if not re.fullmatch(r'[0-9a-f]{40,64}', commit) or run(path, 'merge-base', '--is-ancestor', commit, head, allowed=(0, 1, 128))[0]:
        raise UndoError('That change is not in the branch in use.')
    if kind == 'point':
        return line(path, 'rev-parse', '--verify', f'{commit}^{{tree}}')
    if kind != 'one':
        raise UndoError('Office asked for something this runner does not accept.')
    parents = line(path, 'rev-list', '--parents', '-n', '1', commit).split()[1:]
    if not parents:
        raise UndoError('It is the first change of the project. There is nothing before it.')
    code, text = run(path, 'merge-tree', '--write-tree', '--no-messages', '--name-only', '-z', f'--merge-base={commit}', head, parents[0], allowed=(0, 1, 129))
    if code == 129:
        raise UndoError('To undo one change, this server needs Git 2.40 or later.')
    tree, *names = [item for item in text.split('\0') if item]
    if code:
        found = list(dict.fromkeys(names))
        raise UndoError(f'Later changes touch the same lines of {plain(", ".join(found[:3]), 120)}{" and more" if len(found) > 3 else ""}. '
                        'Undo those first, or return to an earlier point.')
    return tree


def differences(path, head, tree):
    """Each file that would change: its name, what happens to it and how many lines."""
    parts, rows = listed(path, 'diff-tree', '-r', '-z', '--no-renames', '--raw', head, tree), {}
    for about, name in zip(parts[::2], parts[1::2]):
        old, new, _, _, state = about.lstrip(':').split(' ')
        if '160000' in (old, new):
            raise UndoError(f'{plain(name, 80)} is another repository inside this one. Do it in its folder.')
        runs = (new == '100755') - (old == '100755')
        rows[name] = {'state': {'A': 'new', 'D': 'gone'}.get(state[:1], 'changed'), 'added': 0, 'removed': 0, 'binary': False,
                      'runs': {1: 'yes', -1: 'no'}.get(runs, '') if state[:1] != 'D' else ''}
    for item in listed(path, 'diff-tree', '-r', '-z', '--no-renames', '--numstat', head, tree):
        added, removed, name = item.split('\t', 2)
        if added == '-' and _text(path, head, tree, name):  # The project tells Git not to show it. The owner has to see it.
            added, removed = (sum(row.startswith(sign) for row in _lines(path, head, tree, name).split('\n')) for sign in '+-')
        rows[name].update({'binary': True} if added == '-' else {'added': int(added), 'removed': int(removed)})
    if rows:
        names = b'\0'.join(map(os.fsencode, rows)) + b'\0'
        told = listed(path, 'check-attr', '-z', '--stdin', 'filter', given=names)
        if any(name.rpartition('/')[2].lower() == '.gitattributes' for name in rows):  # The change itself may say which programs run.
            try:
                told += listed(path, f'--attr-source={tree}', 'check-attr', '-z', '--stdin', 'filter', given=names)
            except UndoError:
                raise UndoError('It changes .gitattributes, and this server needs Git 2.41 or later to look at that.') from None
        if any(value not in ('unspecified', 'unset') for value in told[2::3]):
            raise UndoError('Some of those files pass through another program, such as Git LFS. Do it in the folder of the project.')
    return rows


def _lines(path, head, tree, name):
    """What changes in a file, from its first mark of place."""
    text = run(path, 'diff', '--text', '--no-ext-diff', '--no-textconv', '--no-color', '--no-renames', head, tree, '--', name)[1]
    return text[start:] if (start := text.find('\n@@') + 1) else ''


def _text(path, head, tree, name):
    """Whether both versions of a file are text, as Git itself tells: nothing empty near the start."""
    sizes = [int(run(path, 'cat-file', '-s', f'{side}:{name}', allowed=(0, 128))[1].strip() or 0) for side in (head, tree)]
    return max(sizes) < 5_000_000 and not any('\0' in run(path, 'cat-file', 'blob', f'{side}:{name}', allowed=(0, 128))[1][:8000] for side in (head, tree))


def unsaved_work(path):
    """Everything that differs from the last change, and which of it Git does not follow yet."""
    found = listed(path, 'status', '--porcelain=v1', '-z', '--untracked-files=all', '--no-renames')
    return {item[3:] for item in found}, {item[3:] for item in found if item.startswith('??')}


def in_the_way(path, rows, loose):
    """A file that Git ignores, such as .env, cannot be saved first. So it is never written over."""
    tracked = set(listed(path, 'ls-files', '-z'))
    for name, row in rows.items():
        spot = path / name
        if row['state'] != 'gone' and any(os.path.lexists(item) and (item.is_symlink() or not item.is_dir()) for item in list(spot.parents)[:name.count('/')]):
            raise UndoError(f'Something else is where {plain(name, 120)} would go. Move it first.')
        if name not in tracked and name not in loose and os.path.lexists(spot):
            raise UndoError(f'{plain(name, 120)} is now a file that Git does not keep, and this would write over it. Move it first.')


def patches(path, head, tree, rows, each=PATCH, most=PATCHES, clean=None):
    """The lines of each file, and a mark in its row when some of them do not fit. ``clean`` takes out what must not be shown."""
    left, found = most, {}
    for name in list(rows)[:FILES]:
        if rows[name]['binary']:
            continue
        if left <= 0:
            rows[name]['cut'] = bool(rows[name]['added'] or rows[name]['removed'])
            continue
        text = ''.join(char if char in '\n\t' or char.isprintable() else '·' for char in _lines(path, head, tree, name))
        whole = len(text)
        if clean:  # Before cutting, and only with whole lines: half a password would not be known as one.
            text = clean(text if whole <= 4 * each else text[:text.rfind('\n', 0, 4 * each) + 1], name)
        found[name] = text[:min(each, left)]
        rows[name]['cut'] = whole > 4 * each or len(text) > len(found[name]) or bool(whole and not text)
        left -= len(found[name])
    return found


def _seen(path, kind, commit):
    head = line(path, 'rev-parse', '--verify', 'HEAD^{commit}')
    ready(path)
    tree = _wanted(path, kind, commit, head)
    rows = differences(path, head, tree)
    if not rows:
        raise UndoError('Nothing would change: the files are already like that.')
    unsaved, loose = unsaved_work(path)
    in_the_way(path, rows, loose)
    clash = sorted(unsaved & set(rows))
    return head, tree, rows, unsaved, clash, sha256('\0'.join([kind, commit, head, tree, *clash]).encode('utf-8', 'surrogateescape')).hexdigest()


def look(project, kind, commit):
    """What would change, for the owner to read before deciding. It touches nothing."""
    head, tree, rows, unsaved, clash, mark = _seen(project.path, kind, commit)
    shown = patches(project.path, head, tree, rows)
    return {'mark': mark, 'branch': plain(line(project.path, 'branch', '--show-current'), 200), 'unsaved': len(unsaved), 'more': max(0, len(rows) - FILES),
            'files': [{'path': named(name), **row, 'clash': name in clash, 'patch': shown.get(name, '')} for name, row in list(rows.items())[:FILES]]}


def commit_tree(path, tree, parent, message, *others):
    who = [] if projects.git(path, 'config', 'user.email') else ['-c', 'user.name=Dev Office', '-c', 'user.email=office@localhost']
    return line(path, *who, 'commit-tree', tree, *(item for name in (parent, *others) for item in ('-p', name)), '-m', message)


def _save(path, head):
    """Keep in a branch of its own everything that was not in Git yet. The folder stays as it is."""
    now, index = time.strftime('%Y-%m-%d-%H%M%S'), path / '.git' / 'dch-saved-index'
    try:
        # What was prepared for the next change may differ from what the file says now, so both are kept.
        prepared, kept = line(path, 'write-tree'), head
        if (path / '.git/index').exists():
            index.write_bytes((path / '.git/index').read_bytes())
        run(path, 'add', '-A', index=index)
        tree = run(path, 'write-tree', index=index)[1].strip()
        if prepared not in (tree, line(path, 'rev-parse', f'{head}^{{tree}}')):
            kept = commit_tree(path, prepared, head, 'Saved by Dev Office: what was prepared for the next change')
        kept = commit_tree(path, tree, kept, 'Saved by Dev Office before going back')
    except OSError as error:
        raise UndoError(f'The work that is not in Git could not be saved first: {error.strerror}.') from None
    finally:
        index.unlink(missing_ok=True)
    taken = set(run(path, 'for-each-ref', '--format=%(refname:short)', f'refs/heads/saved/{now}*')[1].split())  # A branch name has no spaces.
    name = next(name for name in (f'saved/{now}', *(f'saved/{now}-{n}' for n in range(2, len(taken) + 3))) if name not in taken)  # Twice in one second.
    run(path, 'update-ref', f'refs/heads/{name}', kept, '0' * len(kept))  # The zeros make Git refuse to replace a branch.
    return name


def move(path, head, made, words):
    """Take the branch in use and its folder from one change to the next one, or leave both as they were."""
    run(path, 'update-index', '-q', '--refresh', allowed=(0, 1))
    run(path, 'read-tree', '-m', '-u', head, made)  # It stops by itself before writing over anything that is not in Git.
    try:
        run(path, 'update-ref', '-m', words, 'HEAD', made, head)
    except UndoError:
        run(path, 'read-tree', '-m', '-u', made, head)
        raise


def _message(path, kind, commit):
    subject = plain(line(path, 'log', '-1', '--no-show-signature', '--format=%s', commit), 150) or commit[:8]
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
    made = commit_tree(path, tree, head, _message(path, kind, commit))
    try:
        if clash:
            # Their text is in the saved branch. The folder takes the last committed one, and from there the new one.
            known = set(listed(path, 'ls-tree', '-r', '-z', '--name-only', head))
            tracked = set(listed(path, 'ls-files', '-z'))
            if both := [name for name in clash if name in known or name in tracked]:
                run(path, 'restore', '--source', head, '--staged', '--worktree', '--', *both)
            for name in set(clash) - set(both):
                (path / name).unlink(missing_ok=True)
        move(path, head, made, 'Dev Office: go back')
    except (UndoError, OSError) as error:
        if clash:
            kept = set(listed(path, 'ls-tree', '-r', '-z', '--name-only', saved))
            if back := [name for name in clash if name in kept]:
                run(path, 'restore', '--source', saved, '--worktree', '--', *back)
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
