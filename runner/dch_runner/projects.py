"""Find git repositories inside allowed folders and copy one safely. No AI here."""
from collections import Counter
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import tarfile

SKIP = {'node_modules', 'venv', '__pycache__', 'vendor', 'dist', 'build'}
# A repository's own configuration must not start programs while it is inspected.
GIT = ('git', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null')
GIT_ENV = {'GIT_OPTIONAL_LOCKS': '0', 'GIT_TERMINAL_PROMPT': '0', 'GIT_LFS_SKIP_SMUDGE': '1', 'LC_ALL': 'C'}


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


def _safe_member(member, destination):
    try:
        return tarfile.data_filter(member, destination)
    except tarfile.FilterError:
        return None  # Links that leave the project are left out of the copy.


def snapshot(project, destination):
    """Copy the last commit only. Ignored files such as .env never reach the agent."""
    destination.mkdir(parents=True, mode=0o700)
    process = subprocess.Popen(
        [*GIT, '-C', str(project.path), 'archive', '--format=tar', project.commit],
        env={**os.environ, **GIT_ENV}, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL)
    try:
        with tarfile.open(fileobj=process.stdout, mode='r|') as archive:
            archive.extractall(destination, filter=_safe_member)
    except (tarfile.TarError, OSError) as error:
        raise ProjectError(str(error)) from None
    finally:
        process.stdout.close()
        if process.wait() != 0:
            raise ProjectError('git archive could not copy the project.')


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
