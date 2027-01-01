"""Find git repositories inside allowed folders and copy one safely. No AI here."""
from collections import Counter
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess

SKIP = {'node_modules', 'venv', '__pycache__', 'vendor', 'dist', 'build'}
# A repository's own configuration must not start programs while it is inspected.
GIT = ('git', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null')
GIT_ENV = {'GIT_OPTIONAL_LOCKS': '0', 'GIT_TERMINAL_PROMPT': '0', 'GIT_LFS_SKIP_SMUDGE': '1', 'GIT_NO_REPLACE_OBJECTS': '1', 'LC_ALL': 'C',
           # Git would bring by itself what a partial copy lacks, with the session of the owner. Nothing here talks to another computer.
           'GIT_ALLOW_PROTOCOL': 'none', 'GIT_NO_LAZY_FETCH': '1'}


def env():
    return {**os.environ, **GIT_ENV}


class ProjectError(Exception):
    pass


@dataclass(frozen=True)
class Project:
    key: str
    path: Path
    branch: str
    commit: str
    dirty: bool


def git(path, *args):
    """Return a command's output, or an empty string when git refuses."""
    try:
        result = subprocess.run([*GIT, '-C', str(path), *args], env={**os.environ, **GIT_ENV},
                                capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return result.stdout.decode('utf-8', 'replace').strip() if result.returncode == 0 else ''


def repositories(root, depth):
    """Yield repository paths without following links or entering repositories."""
    if (root / '.git').exists():
        yield root
        return
    if depth <= 0:
        return
    try:
        children = sorted(item for item in root.iterdir()
                          if item.is_dir() and not item.is_symlink()
                          and not item.name.startswith('.') and item.name not in SKIP)
    except OSError:
        return
    for child in children:
        yield from repositories(child, depth - 1)


def describe(key, path):
    return Project(
        key=key, path=path, branch=git(path, 'branch', '--show-current'),
        commit=git(path, 'rev-parse', '--verify', '-q', 'HEAD'),
        dirty=bool(git(path, 'status', '--porcelain', '--untracked-files=normal')),
    )


def discover(folders):
    found = {}
    for folder in folders:
        for path in repositories(folder.path, folder.depth):
            inner = path.relative_to(folder.path).as_posix()
            key = folder.name if inner == '.' else f'{folder.name}/{inner}'
            if key.isprintable() and len(key) <= 200:
                found[key] = describe(key, path)
    return found


def _parts(name):
    """The folders of a path that Git keeps, or nothing when it could leave the copy."""
    parts = name.split('/')
    return parts if all(part and part not in ('.', '..') and part.lower() != '.git' for part in parts) else None


def _write(source, size, path, mode):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode), 'wb') as file:
        while size:
            data = source.read(min(size, 1 << 20))
            if not data:
                raise ProjectError('Git stopped halfway.')
            file.write(data)
            size -= len(data)


def snapshot(project, destination):
    """Copy the last commit only, exactly as Git keeps it. Ignored files such as .env never reach the agent.

    ``git archive`` is not used: it obeys the .gitattributes of the project, which can run other programs of this
    computer, leave files out or change their text.
    """
    destination.mkdir(parents=True, mode=0o700)
    line, env = [*GIT, '-C', str(project.path)], {**os.environ, **GIT_ENV}
    try:
        listed = subprocess.run([*line, 'ls-tree', '-r', '-z', '--full-tree', project.commit], env=env, capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
        if listed.returncode:
            raise ProjectError('Git could not list the files of the project.')
        links = {}
        with subprocess.Popen([*line, 'cat-file', '--batch'], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            for row in listed.stdout.split(b'\0')[:-1]:
                about, _, name = row.partition(b'\t')
                mode, kind, blob = about.decode().split(' ')
                parts = _parts(name := os.fsdecode(name))
                if not parts:
                    continue
                path = destination / name
                path.parent.mkdir(parents=True, exist_ok=True)
                if kind != 'blob':
                    path.mkdir(exist_ok=True)  # Another repository inside this one.
                    continue
                process.stdin.write(f'{blob}\n'.encode())
                process.stdin.flush()
                answer = process.stdout.readline().split()
                if len(answer) != 3 or answer[1] != b'blob':
                    raise ProjectError('Git does not have one of the files.')
                if mode == '120000':
                    links[path] = os.fsdecode(process.stdout.read(int(answer[2])))
                else:
                    _write(process.stdout, int(answer[2]), path, 0o755 if mode == '100755' else 0o644)
                process.stdout.read(1)
            process.stdin.close()
        for path, target in links.items():  # Last, so nothing is ever written through one.
            path.symlink_to(target)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise ProjectError(str(error)) from None
    root = os.path.realpath(destination)  # Links that leave the project are left out.
    for path in [path for path in links if not os.path.realpath(path).startswith(root + '/')]:
        path.unlink()


def blobs(project):
    """The version git keeps of each file. The same version means the same content, without opening it."""
    rows = (row.partition('\t') for row in git(project.path, 'ls-tree', '-r', '-z', project.commit).split('\0'))
    return {path: about.split(' ')[2] for about, _, path in rows if about.count(' ') == 2}


def tree(root, limit=1500):
    """List the copied files so the agent starts with a map."""
    names = []
    for folder, folders, files in os.walk(root):
        folders.sort()
        for name in sorted(files):
            names.append(os.path.relpath(os.path.join(folder, name), root))
            if len(names) >= limit:
                return names, True
    return names, False


def outline(files, limit=300):
    """A map worth its tokens: every file of a small project, by folder, or the folders of a large one."""
    if len(files) <= limit:
        folders = {}
        for name in files:
            folder, _, file = name.rpartition('/')
            folders.setdefault(folder, []).append(file)
        return [f'{folder or "."}/ {", ".join(names)}' for folder, names in folders.items()]  # Each folder is written once.
    top = [name for name in files if '/' not in name][:50]
    inner = [name.split('/')[:-1] for name in files if '/' in name]
    for depth in (4, 3, 2, 1):
        folders = Counter('/'.join(parts[:depth]) for parts in inner)
        if len(folders) <= limit:
            break
    return top + [f'{folder}/ ({number} files)' for folder, number in sorted(folders.items())[:limit]]
