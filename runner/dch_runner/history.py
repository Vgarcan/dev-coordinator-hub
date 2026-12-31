"""Branches and latest changes of a repository. It only reads: no AI, no network and nothing is modified."""
from hashlib import sha256

from . import __version__
from .agent import plain
from .projects import git

COMMITS = 80
BRANCHES = 40


def _refs(path):
    """Every branch here and on the remotes, newest first."""
    lines = git(path, 'for-each-ref', '--sort=-committerdate', '--format=%(refname)%00%(objectname)%00%(symref)',
                'refs/heads', 'refs/remotes').splitlines()
    rows = [line.split('\0') for line in lines if line.count('\0') == 2]
    return [(name, commit) for name, commit, symbolic in rows if not symbolic]


def mark(project):
    """Changes only when there is something new to show."""
    state = [__version__, project.branch, project.commit, git(project.path, 'status', '--porcelain', '--untracked-files=normal'), *map(str, _refs(project.path))]
    return sha256('\n'.join(state).encode()).hexdigest()


def _base(path, names):
    """The branch the others start from. The remote's copy counts when it is ahead of the one here."""
    head = git(path, 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD').removeprefix('origin/')
    name = next((item for item in (head, 'main', 'master') if item and {f'refs/heads/{item}', f'refs/remotes/origin/{item}'} & names), '')
    here, there = f'refs/heads/{name}', f'refs/remotes/origin/{name}'
    if name and there in names and (here not in names or git(path, 'rev-list', '--count', f'{here}..{there}') != '0'
                                    and git(path, 'rev-list', '--count', f'{there}..{here}') == '0'):
        return name, there
    return name, here if name else ''


def _count(text):
    return int(text) if text.isdigit() else 0


def _inside(path, commit, refs, base):
    """The newest other branch that already has everything this one has."""
    holders = set(git(path, 'for-each-ref', '--format=%(refname)', '--contains', commit, 'refs/heads', 'refs/remotes').splitlines())
    found = next((ref for ref, tip in refs if ref in holders and tip != commit), '')
    name = found.split('/', 2 if found.startswith('refs/heads/') else 3)[-1]
    return '' if name == base else plain(name, 200)


def read(project):
    path, refs = project.path, _refs(project.path)
    names = {name for name, _ in refs}
    base, base_ref = _base(path, names)
    remotes = git(path, 'remote').split()
    local = {name.removeprefix('refs/heads/') for name in names if name.startswith('refs/heads/')}
    branches = []
    for ref, commit in refs:
        here = ref.startswith('refs/heads/')
        name = ref.split('/', 2 if here else 3)[-1]
        if not here and name in local:
            continue  # It is the same branch, already listed.
        if len(branches) == BRANCHES:
            break
        behind, _, ahead = git(path, 'rev-list', '--left-right', '--count', f'{base_ref}...{ref}', '--').partition('\t') if base_ref else ('', '', '')
        branches.append({'name': plain(name, 200), 'commit': commit, 'here': here, 'ahead': _count(ahead), 'behind': _count(behind),
                         'inside': _inside(path, commit, refs, base) if _count(ahead) else '',
                         'unsent': _count(git(path, 'rev-list', '--count', ref, '--not', '--remotes', '--')) if here and remotes else 0})
    unsent = set(git(path, 'rev-list', '--max-count=500', '--branches', 'HEAD', '--not', '--remotes', '--').split()) if remotes else set()
    log = git(path, 'log', '--date-order', f'--max-count={COMMITS + 1}', '--branches', '--remotes', 'HEAD', '--no-show-signature',
              '--format=%H%x1f%P%x1f%ct%x1f%an%x1f%(trailers:key=Co-Authored-By,valueonly,separator=%x1d)%x1f%s%x1e', '--')
    commits = []
    for entry in log.split('\x1e'):
        parts = entry.strip('\n').split('\x1f')
        if len(parts) == 6 and parts[2].isdigit():
            # Addresses stay here. Office only gets names.
            helpers = [plain(item.split('<')[0].strip(), 60) for item in parts[4].split('\x1d') if item.split('<')[0].strip()]
            commits.append({'id': parts[0], 'parents': parts[1].split()[:8], 'time': int(parts[2]), 'author': plain(parts[3], 80),
                            'helpers': helpers[:3], 'subject': plain(parts[5], 200), 'unsent': parts[0] in unsent})
    where = [git(path, 'remote', 'get-url', name) for name in remotes]
    return {'branch': project.branch[:200], 'base': base[:200], 'base_commit': dict(refs).get(base_ref, ''),
            'remote': '' if not remotes else 'GitHub' if any('github.com' in address for address in where) else 'the remote copy',
            'changed': len(git(path, 'status', '--porcelain', '--untracked-files=normal').splitlines()),
            'branches': branches, 'commits': commits[:COMMITS], 'more': len(commits) > COMMITS}
