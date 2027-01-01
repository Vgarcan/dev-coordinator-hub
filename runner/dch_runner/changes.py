"""What an agent changed in its copy of a project: keep it in a branch of its own, run the tests and, when the owner accepts, join it. No AI here.

A model wrote that copy, so nothing in it is trusted. This host reads the files one by one, leaves links out and runs nothing
from them outside a closed zone. Until the owner accepts, the folder of the project and its branch in use stay as they were.
"""
from dataclasses import replace
from hashlib import sha256
import json
import os
import re
import stat
import subprocess
import threading
import time

from . import gate, jail, keys, projects, undo
from .agent import SHOWS, Cancelled, plain, stop
from .undo import UndoError, line, listed, run

BRANCH = re.compile(r'agents/[1-9][0-9]{0,6}(-[1-9][0-9]?)?')
FILES, LARGEST, TOTAL, MOST = 300, 5_000_000, 20_000_000, 300_000
PATCH, PATCHES, SENT = 20_000, 120_000, 350_000
PICTURE = 1_500_000
TEST_SECONDS, CHECK_SECONDS, TAIL = 600, 300, 3000
TOOLS = ('.venv', 'venv', 'node_modules')
ANSI = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')


def tools(project, work):
    """What is already installed for the project in its own folder. Git ignores it, so the copy lacks it. Links are not followed."""
    found = {}
    inner = sorted(item.name for item in project.path.iterdir() if item.is_dir() and not item.is_symlink() and not item.name.startswith('.'))
    for folder in ('', *inner[:40]):
        for name in TOOLS:
            place = f'{folder}/{name}' if folder else name
            path = project.path / place
            if (path.is_dir() and not path.is_symlink() and place.isprintable() and ':' not in place and not os.path.lexists(work / place)
                    and (name == 'node_modules' or (path / 'pyvenv.cfg').is_file())):
                found[place] = path
    return dict(list(found.items())[:6])


def _fail(error):
    raise UndoError(f'The copy could not be read: {error.strerror}.')


def _mark(name, folder, size):
    """What identifies the content of a file. It is opened from its own folder, never through a link, and read in pieces.

    ``size`` is the one it had before, if that is known. A large file with another size changed for sure, so it is not read.
    """
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder), 'rb') as file:
        about = os.fstat(file.fileno())
        if not stat.S_ISREG(about.st_mode):
            raise UndoError('The copy changed while it was being read.')
        runs = bool(about.st_mode & 0o100)
        if size is not None and about.st_size > LARGEST and about.st_size != size:
            return '', runs, about.st_size
        mark = sha256()
        while data := file.read(1 << 20):
            mark.update(data)
        return mark.hexdigest(), runs, about.st_size


def marks(root, before=None, also=()):
    """Every ordinary file of a copy with what identifies its content, and the links it has.

    With ``before``, only the files it has and the ones in ``also`` are read. Whoever wrote the copy may have left
    anything in it, or something may still be running there, so each folder is opened from the one above it.
    """
    files, links, seen = {}, set(), 0
    for folder, folders, names, place in os.fwalk(root, onerror=_fail):
        folders[:] = [name for name in folders if name.lower() != '.git']
        seen += len(folders) + len(names)
        if seen > MOST:
            raise UndoError('The copy has too many files to read.')
        for name in [*names, *folders]:
            try:
                mode, inner = os.stat(name, dir_fd=place, follow_symlinks=False).st_mode, os.path.relpath(os.path.join(folder, name), root)
                if stat.S_ISLNK(mode):
                    links.add(inner)
                    if name in folders:
                        folders.remove(name)
                elif stat.S_ISREG(mode) and name.lower() != '.git' and (before is None or inner in before or inner in also):
                    files[inner] = _mark(name, place, None if before is None else before[inner][2] if inner in before else -1)
            except OSError as error:
                _fail(error)
    return files, links


def _read(root, name):
    """A file of a copy, opening one folder after another. A link in the way is never followed."""
    *folders, last = name.split('/')
    place = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for folder in folders:
            inner = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=place)
            os.close(place)
            place = inner
        with os.fdopen(os.open(last, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=place), 'rb') as file:
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                raise UndoError('The copy changed while it was being read.')
            return file.read(LARGEST + 1)
    except OSError as error:
        _fail(error)
    finally:
        os.close(place)


def shown(folder):
    """The pictures an agent took for the owner: their name and their bytes. Office makes its own copy of each one."""
    found = []
    try:
        names = sorted(name for name in os.listdir(folder) if name.lower().endswith(('.jpg', '.jpeg', '.png')))
    except OSError:
        return found
    for name in names:
        try:
            data = _read(folder, name)
        except UndoError:
            continue
        if data.startswith((b'\xff\xd8\xff', b'\x89PNG')) and len(data) <= PICTURE and len(found) < SHOWS:
            found.append((plain(name.rpartition('.')[0], 60), data))
    return found


def tip(project, branch):
    return line(project.path, 'for-each-ref', '--format=%(objectname)', f'refs/heads/{branch}')


def starting(project, branch, commit):
    """The project as a change that waits for the owner left it. Office may only name the end of a branch of the agents."""
    if not BRANCH.fullmatch(branch) or tip(project, branch) != commit:
        raise UndoError('The branch of that change is not as it was.')
    return replace(project, commit=commit)


def _free(project, branch):
    """A new branch for it. What an earlier attempt left is never written over."""
    return next(name for name in (branch, *(f'{branch}-{number}' for number in range(2, 100))) if not tip(project, name))


def keep(project, start, branch, work, before, message):
    """Save what differs from before in a branch. Returns what the owner has to read, or nothing when nothing changed.

    A change is always one commit on top of the project, also after several corrections. What was added and then taken away
    would otherwise reach the history without being on the screen.
    """
    path, (old, links), index = project.path, before, work.parent / 'index'
    run(path, 'read-tree', start, index=index)
    # Of the new files, only the ones that the project does not tell Git to leave out, such as what its tests create.
    added = set(listed(work, f'--git-dir={path}/.git', f'--work-tree={work}', 'ls-files', '-o', '--exclude-standard', '-z', index=index))
    new, others = marks(work, old, added)
    touched = sorted(name for name, mark in new.items() if old.get(name) != mark)
    gone = sorted(set(old) - set(new))
    if len(touched) + len(gone) > FILES:
        raise UndoError(f'It changed {len(touched) + len(gone)} files, and the most is {FILES}. Ask for a smaller change.')
    rows, size = [f'0 {"0" * len(start)}\t{name}' for name in gone], 0
    for name in touched:
        data = _read(work, name)
        size += len(data)
        if len(data) > LARGEST or size > TOTAL:
            raise UndoError(f'{plain(name, 120)} is too large to keep in Git.')
        blob = run(path, 'hash-object', '-w', '--stdin', given=data)[1].strip()
        rows.append(f'{"100755" if new[name][1] else "100644"} {blob}\t{name}')
    left = len(others - links)
    if rows:
        run(path, 'update-index', '-z', '--index-info', given=b'\0'.join(map(os.fsencode, rows)) + b'\0', index=index)
    tree = run(path, 'write-tree', index=index)[1].strip()
    if tree == line(path, 'rev-parse', f'{start}^{{tree}}'):
        return None
    fresh, base = start == project.commit, line(path, 'merge-base', project.commit, start)
    made = undo.commit_tree(path, tree, base, message if fresh else _signed(message, _helpers(path, '-1', start)))
    about = describe(project, made)  # Before it has a branch: what cannot be shown whole is not kept.
    branch = _free(project, branch) if fresh else branch
    run(path, 'update-ref', f'refs/heads/{branch}', made, '0' * len(made) if fresh else start)
    return {'branch': branch, 'commit': made, 'left': left, **about}


def _helpers(path, *which):
    """Who took part in some commits, as Git writes it at the end of each one."""
    found = run(path, 'log', '--format=%(trailers:key=Co-Authored-By)', *which)[1]
    return list(dict.fromkeys(row.strip() for row in found.splitlines() if row.strip()))


def _signed(message, others):
    return '\n'.join([message, *(row for row in others[:5] if row not in message)])


def message(title, agent, number):
    agent = plain(agent, 40).replace('<', '').replace('>', '') or 'Agent'
    return f'{title}\n\nMade by {agent} for request #{number} of Dev Office.\n\nCo-Authored-By: {agent} <agents@localhost>'


def describe(project, commit):
    """Everything that would reach the branch in use, for the owner to read. Every file is named, and a difference that does not fit says so."""
    path = project.path
    base = line(path, 'merge-base', project.commit, commit)
    rows = undo.differences(path, base, commit)
    if len(rows) > FILES:
        raise UndoError(f'The whole change has {len(rows)} files, and the most is {FILES}. Accept it in parts or ask for less.')
    shown = undo.patches(path, base, commit, rows, PATCH, PATCHES)
    files = [{'path': undo.named(name), **row, 'patch': shown.get(name, '')} for name, row in rows.items()]
    size = {number: len(json.dumps(row['patch'])) for number, row in enumerate(files)}
    over = len(json.dumps(files)) - SENT  # Office takes half a megabyte, and some alphabets need six bytes for each letter.
    for number in sorted(size, key=size.get, reverse=True):
        if over <= 0 or not files[number]['patch']:
            break
        files[number].update(patch='', cut=True)
        over -= size[number]
    if over > 0:
        raise UndoError('The names of its files are too long to show them all. Ask for a smaller change.')
    return {'base': base, 'more': 0, 'files': files}


def pending(project, commit):
    """What a change which still waits is called, and the files that it touches."""
    path = project.path
    title = plain(line(path, 'log', '-1', '--no-show-signature', '--format=%s', commit), 150)
    return title, [plain(name, 200) for name in listed(path, 'diff-tree', '-r', '-z', '--name-only', '--no-renames', line(path, 'merge-base', project.commit, commit), commit)][:60]


def _listen(source, said):
    """Keep the end of what a command says, in memory: it could hold a key, and a file would stay if this computer stopped."""
    with source:
        while data := source.read1(65536):
            said[:] = (said + data)[-8 * TAIL:]


def _attempt(config, project, words, folder, tools, beat, given, seconds, way=None, secrets=()):
    """Run a command on a clean copy of a commit, in a closed zone. Returns whether it went well and how it ended."""
    copy, said = folder / 'trial', bytearray()
    projects.snapshot(project, copy)
    began = time.monotonic()
    try:
        with jail.handed(given) as file:
            process = subprocess.Popen(jail.alone(config, words, copy, tools, file, way), env=jail.inside(tools), stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True, pass_fds=() if file is None else (file,))
            listener = threading.Thread(target=_listen, args=(process.stdout, said), daemon=True)
            listener.start()
            try:
                while process.poll() is None and time.monotonic() - began < seconds:
                    if beat([]):
                        raise Cancelled
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
                late = process.poll() is None
            finally:
                if process.poll() is None:
                    stop(process)
                listener.join(10)
    finally:
        wipe(copy)
    said = ANSI.sub('', said.decode('utf-8', 'replace'))
    said = ''.join(char if char in '\n\t' or char.isprintable() else ' ' for char in said).strip()
    said = (keys.cover(said, secrets) if secrets else said)[-TAIL:]
    if late:
        said = f'{said}\nIt was stopped after {seconds // 60} minutes.'.strip()
    return {'ok': process.returncode == 0 and not late, 'seconds': round(time.monotonic() - began), 'tail': said}


def test(config, project, commit, words, folder, tools, beat, given=None):
    """Run the tests of the project on a clean copy of that commit. ``given`` are its variables, with test values."""
    return _attempt(config, replace(project, commit=commit), words, folder, tools, beat, given, TEST_SECONDS)


def check(config, project, words, folder, given, find=gate.outside):
    """Run the check of the owner with the real keys of the project. It reaches the addresses of those keys and nothing else."""
    real = keys.values(config, project.key)
    if not real:
        raise keys.KeyProblem('This server has no real keys for that project.')
    hosts, secrets = sorted({host for _, listed in real.values() for host in listed}), [value for value, _ in real.values()]
    told, found = given | {name: value for name, (value, _) in real.items()}, tools(project, folder)
    if not hosts:
        return _attempt(config, project, words, folder, found, lambda lines: False, told, CHECK_SECONDS, secrets=secrets) | {'hosts': [], 'refused': []}
    way = folder / 'gate'
    with gate.Gate(way, hosts, find) as door:
        result = _attempt(config, project, words, folder, found, lambda lines: False, told, CHECK_SECONDS, way, secrets)
        return result | {'hosts': hosts, 'refused': keys.cover('\n'.join(door.refused), secrets, loose=True).split('\n') if door.refused else []}


def wipe(folder):
    """Delete a copy, whatever is in it: folders without permissions, or so deep that their path is too long. Links are never followed."""
    if os.path.lexists(folder):
        for line in (['chmod', '-R', 'u+rwx', '--', str(folder)], ['rm', '-rf', '--', str(folder)]):
            try:
                subprocess.run(line, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
            except (OSError, subprocess.TimeoutExpired):
                pass  # What is left is deleted before the next work starts.


def join(project, branch, commit, title):
    """Add a change that the owner accepted to the branch in use, as one change that can be undone at once."""
    path = project.path
    if not BRANCH.fullmatch(branch) or not re.fullmatch(r'[0-9a-f]{40,64}', commit):
        raise UndoError('Office asked for something this runner does not accept.')
    head = line(path, 'rev-parse', '--verify', 'HEAD^{commit}')
    if not run(path, 'merge-base', '--is-ancestor', commit, head, allowed=(0, 1, 128))[0]:
        return {'commit': head, 'tested': True}  # It is already there: only the answer was lost.
    if tip(project, branch) != commit:
        raise UndoError('That branch has changed since you looked. Load the page again.')
    undo.ready(path)
    if line(path, 'rev-list', '--parents', '-n', '1', commit).split()[1:] == [head]:
        made = commit
    else:
        code, text = run(path, 'merge-tree', '--write-tree', '--no-messages', '--name-only', '-z', head, commit, allowed=(0, 1))
        tree, *names = [item for item in text.split('\0') if item]
        if code:
            found = list(dict.fromkeys(names))
            raise Conflict(f'The project has changed since then, on the same lines of {plain(", ".join(found[:3]), 120)}{" and more" if len(found) > 3 else ""}.')
        who = _helpers(path, f'{head}..{commit}')
        made = undo.commit_tree(path, tree, head, '\n\n'.join([plain(title, 150) or 'Work of the agents', *(['\n'.join(who[:5])] if who else [])]), commit)
    rows = undo.differences(path, head, made)
    unsaved, loose = undo.unsaved_work(path)
    if clash := sorted(unsaved & set(rows)):
        raise UndoError(f'{plain(clash[0], 120)} has work that is not in Git, and this would write over it. Save it in Git first.')
    undo.in_the_way(path, rows, loose)
    undo.move(path, head, made, 'Dev Office: accept a change')
    run(path, 'update-ref', '-d', f'refs/heads/{branch}', commit, allowed=(0, 1, 128))  # Everything in it is now in the branch in use.
    return {'commit': made, 'tested': line(path, 'rev-parse', f'{made}^{{tree}}') == line(path, 'rev-parse', f'{commit}^{{tree}}')}


class Conflict(UndoError):
    """The agent has to do it again on the project as it is now."""


def attend(project, order):
    """Join what the owner accepted. Returns what Office has to know."""
    try:
        branch, commit, title = (order.get(key) if isinstance(order.get(key), str) else '' for key in ('branch', 'commit', 'title'))
        return {'done': join(project, branch, commit, title)}
    except UndoError as error:
        return {'error': plain(error), 'again': isinstance(error, Conflict)}
