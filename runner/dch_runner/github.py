"""Bring a project of GitHub, and send there the changes the owner has read. No AI here.

The key lives only on this host. Only the limited kind is taken, so GitHub itself keeps it to the repositories the owner
chose. Sending only adds: it never forces, never deletes and never sends a tag.

Git never talks to GitHub from the folder of a project. It does it from an empty repository of its own that borrows the
objects, with no settings of anybody: neither the project nor the session of the owner can change the address or the key.
"""
from base64 import b64encode
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import resource
import shutil
import signal
import subprocess
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import leaks, places, projects, undo
from .agent import plain
from .config import ConfigError, private_text
from .undo import UndoError

KEY = re.compile(r'github_pat_[A-Za-z0-9_]{20,250}')
REPO = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/(?!\.{1,2}$)[A-Za-z0-9_.-]{1,100}')
NEW = '/settings/personal-access-tokens/new?name=Dev+Office&description=Bring+projects+and+send+accepted+changes&contents=write&expires_in=366'
PAGES, COMMITS = 3, 50
LARGEST, LEFT, MANY = 2 * 10**9, 3 * 10**9, 200_000  # Of what is brought, what must stay free on the disk, and how many files.
SOON = timedelta(days=14)
TEMPORARY = '.dch-github-'
# What a connection may take from this computer. Everything else, such as the key of another program, stays out.
KEPT = ('PATH', 'LANG', 'http_proxy', 'https_proxy', 'HTTPS_PROXY', 'all_proxy', 'ALL_PROXY', 'no_proxy', 'NO_PROXY', 'SSL_CERT_FILE', 'SSL_CERT_DIR')


class GitHubError(Exception):
    """Something the owner can understand. ``key`` says that the key itself has to be changed."""

    def __init__(self, message, key=False):
        super().__init__(message)
        self.key = key


class _NoRedirects(HTTPRedirectHandler):
    """Following a redirect would take the key somewhere else."""

    def redirect_request(self, *args):
        return None


def key_of(config):
    """The key of this host, or nothing when the owner has not given one."""
    if not config.github.key_file.exists():
        return ''
    try:
        found = private_text(config.github.key_file, 'The GitHub key')
    except ConfigError as error:
        raise GitHubError(str(error), key=True) from None
    return check_key(found)


def check_key(text):
    if not KEY.fullmatch(text):
        raise GitHubError('That is not a limited key of GitHub. The ones Office takes start with github_pat_ and only reach the repositories you choose.', key=True)
    return text


def _ask(config, key, path):
    request = Request(config.github.api + path, headers={
        'Accept': 'application/vnd.github+json', 'Authorization': f'Bearer {key}', 'X-GitHub-Api-Version': '2026-03-10', 'User-Agent': 'runner/1'})
    try:
        with build_opener(_NoRedirects).open(request, timeout=10) as answer:
            return json.loads(answer.read(20_000_000)), answer.headers
    except HTTPError as error:
        error.close()
        if error.code == 401:
            raise GitHubError('GitHub does not accept the key any more. Make a new one and run dch-runner github.', key=True) from None
        raise GitHubError(f'GitHub answered {error.code}.') from None
    except (URLError, OSError, ValueError) as error:
        raise GitHubError(f'GitHub could not be reached: {plain(getattr(error, "reason", error), 120)}.') from None


def repositories(config, key):
    """The repositories the key shows, the ones used last first, and the day it ends when GitHub says it."""
    found, ends = {}, ''
    for page in range(1, PAGES + 1):
        rows, headers = _ask(config, key, f'/user/repos?per_page=100&sort=pushed&page={page}')
        if not isinstance(rows, list):
            raise GitHubError('GitHub answered something else.')
        told = str(headers.get('GitHub-Authentication-Token-Expiration') or '')[:10]
        ends = told if re.fullmatch(r'\d{4}-\d{2}-\d{2}', told) else ''
        for row in rows:
            name = row.get('full_name') if isinstance(row, dict) else None
            if isinstance(name, str) and REPO.fullmatch(name) and not row.get('archived') and not row.get('disabled'):
                # One that does not say so counts as public: that is the careful side.
                found[name] = {'private': row.get('private') is True, 'size': row['size'] * 1024 if type(row.get('size')) is int else 0}
        if len(rows) < 100:
            break
    return found, ends


def state(config):
    """What Office may show: the names, the day the key ends and what is wrong with it. Nothing without a key."""
    try:
        key = key_of(config)
        if not key:
            return None
        found, ends = repositories(config, key)
    except GitHubError as error:
        if not error.key:
            raise
        return {'repos': {}, 'ends': '', 'problem': str(error)}
    try:
        late = bool(ends) and datetime.fromisoformat(ends) - datetime.now() < SOON
    except ValueError:
        late = False
    return {'repos': found, 'ends': ends, 'problem': f'The key of GitHub ends on {ends}. Make a new one and run dch-runner github.' if late else ''}


def address(config, repo):
    return f'{config.github.url}/{repo}.git'


def repo_of(config, text):
    """The repository that an address of Git names, when it is in GitHub."""
    host, text = urlsplit(config.github.url).netloc, re.sub(r'^(https?://)[^/@]+@', r'\1', text.strip())
    for start in (f'{config.github.url}/', f'https://{host}/', f'git@{host}:', f'ssh://git@{host}/'):
        if text.lower().startswith(start.lower()):
            name = text[len(start):].strip('/').removesuffix('.git')
            return name if REPO.fullmatch(name) else ''
    return ''


def _git(config, key, folder, *args, allowed=(0,), seconds=120, largest=None):
    """Run git in a folder of this program with the key and without any settings. The key never goes in the line, which others could read."""
    scheme = urlsplit(config.github.url).scheme
    line = ['git', '-C', str(folder)]
    for option in ('credential.helper=', 'core.askPass=', 'core.hooksPath=/dev/null', 'core.fsmonitor=false', 'protocol.allow=never', f'protocol.{scheme}.allow=always',
                   'http.followRedirects=false', 'submodule.recurse=false', 'push.recurseSubmodules=no', 'push.followTags=false', 'gc.auto=0', 'maintenance.auto=false'):
        line += ['-c', option]
    secret = b64encode(f'x-access-token:{key}'.encode()).decode()
    header = f'Authorization: Basic {secret}'
    env = {**{name: os.environ[name] for name in KEPT if name in os.environ}, **projects.GIT_ENV, 'GIT_ALLOW_PROTOCOL': scheme, 'HOME': str(folder), 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
           'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': f'http.{config.github.url}/.extraHeader', 'GIT_CONFIG_VALUE_0': header}
    try:
        process = subprocess.Popen([*line, *args], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    except OSError as error:
        raise GitHubError(f'Git could not start: {error.strerror}.') from None
    if largest:  # No file that it writes may be larger, whatever the other side said about its size.
        with suppress(OSError):
            resource.prlimit(process.pid, resource.RLIMIT_FSIZE, (largest, largest))
    try:
        out, problem = process.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise GitHubError('GitHub took too long.') from None
    out, problem = (item.decode('utf-8', 'replace').replace(key or header, '…').replace(secret, '…') for item in (out, problem))
    if process.returncode not in allowed:
        raise GitHubError(_why(out + '\n' + problem))
    return process.returncode, out


def _why(text):
    """What GitHub or git said, in the words of the owner."""
    low = text.lower()
    for words, told in (
            (('without `workflow', 'without `workflows'), 'It changes the automations of GitHub (.github/workflows), and the key may not do that. Send this one from the terminal.'),
            (('gh013', 'push declined', 'protected branch', 'repository rule'), 'GitHub has rules for that branch and did not take it.'),
            (('fetch first', 'non-fast-forward', 'stale info', 'incorrect old value', 'cannot lock ref'), 'GitHub has changes that are not here. Nothing was sent, and nothing there was touched.'),
            (('error: 403', 'write access to repository not granted', 'permission to'), 'The key cannot write in that repository. Add it to the key on the page of GitHub, with permission to write its contents.'),
            (('error: 401', 'could not read username', 'authentication failed'), 'GitHub does not accept the key for that repository.'),
            (('repository not found', 'error: 404', 'not found'), 'The key does not reach that repository. Add it to the key on the page of GitHub.'),
            (('could not resolve host', 'failed to connect', 'timed out', 'could not connect'), 'GitHub could not be reached.')):
        if any(word in low for word in words):
            rule = next((plain(row.removeprefix('remote:'), 150) for row in text.splitlines() if row.startswith('remote: -')), '')
            return f'{told} It says: {rule.lstrip("- ")}' if rule and 'rules' in told else told
    said = [row for row in text.splitlines() if row.strip()]
    return f'GitHub did not take it: {plain(said[-1], 160)}' if said else 'GitHub did not take it.'


def sweep(config):
    """Remove what a stop in the middle left behind. Only folders that this program names."""
    for root in (config.state_dir, *([config.places.folder.path] if config.places else [])):
        for item in root.glob(TEMPORARY + '*') if root.is_dir() else ():
            if item.is_dir() and not item.is_symlink():
                shutil.rmtree(item, ignore_errors=True)


def bring(config, offered, name, repo):
    """Copy a repository into the projects folder. It shows up only when it is whole."""
    key, target = key_of(config), places.target(config, name)
    if not key:
        raise GitHubError('This server has no key of GitHub.')
    if repo not in offered:
        raise GitHubError('That repository is no longer on the list of this server.')
    folder, size = config.places.folder.path, offered[repo]['size']
    if size > LARGEST or shutil.disk_usage(folder).free - 2 * size < LEFT:
        raise GitHubError('It is too large to bring from here, or the disk of the server is almost full.')
    temporary = Path(tempfile.mkdtemp(prefix=TEMPORARY, dir=folder))
    try:
        _git(config, key, temporary, 'clone', '-q', '--template=', '--no-recurse-submodules', '--no-checkout', '--', address(config, repo), str(temporary / 'copy'), seconds=900, largest=LARGEST)
        if not projects.git(temporary / 'copy', 'rev-parse', '--verify', '-q', 'HEAD'):
            raise GitHubError('That repository is empty. Start the project here, and then send it there.')
        # A few kilobytes can hold files of many gigabytes, so they are added up before any is written.
        sizes = [int(size) if size.isdigit() else 0 for size in
                 (row.partition('\t')[0].split()[3] for row in undo.listed(temporary / 'copy', 'ls-tree', '-r', '-l', '-z', '--full-tree', 'HEAD'))]
        total = sum(max(size, 4096) for size in sizes)
        if total > LARGEST or len(sizes) > MANY or shutil.disk_usage(folder).free - total < LEFT:
            raise GitHubError('Its files take too much room, so it was not brought.')
        try:
            _git(config, '', temporary / 'copy', 'reset', '-q', '--hard', 'HEAD', seconds=600)
        except GitHubError:  # Names that would leave the folder or touch .git, for example.
            raise GitHubError('This server does not accept some of its files, so it was not brought.') from None
        if os.path.lexists(target):
            raise GitHubError(f'There is already something called {name} in the projects folder.')
        (temporary / 'copy').chmod(0o700)  # It may be private there, and other people may use this computer.
        (temporary / 'copy').rename(target)
    except OSError as error:
        raise GitHubError(f'The folder could not be created: {error.strerror}.') from None
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


def attend_bring(config, offered, order):
    """Bring what Office asks and return the problem, or an empty string."""
    try:
        bring(config, offered, order.get('name'), order.get('source'))
    except (GitHubError, places.PlaceError, UndoError) as error:
        return plain(error)
    return ''


@contextmanager
def _borrowed(config, project):
    """An empty repository that reads the objects of the project, and none of its settings."""
    temporary = Path(tempfile.mkdtemp(prefix=TEMPORARY, dir=config.state_dir))
    try:
        _git(config, '', temporary, 'init', '-q', '--bare', '--template=', '--object-format=sha1', '-b', 'main')
        info = temporary / 'objects/info'
        info.mkdir(exist_ok=True)
        (info / 'alternates').write_text(f'{project.path}/.git/objects\n', encoding='utf-8')
        yield temporary
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


def remote_of(config, project):
    """The name of the remote copy and the repository it is. Both are empty when the project has none yet."""
    names = projects.git(project.path, 'remote').split()
    if not names:
        return '', ''
    name = 'origin' if 'origin' in names else names[0]
    repo = repo_of(config, projects.git(project.path, 'config', '--get', f'remote.{name}.url'))
    if not repo:
        raise GitHubError('The copy of this project is not in GitHub, so it is not sent from here.')
    return name, repo


def _pushed(config, key, folder, repo, head, branch, *more):
    """Add to a branch of GitHub. Git refuses by itself when that would lose something there."""
    _git(config, key, folder, 'push', '--porcelain', '--no-verify', '--no-signed', *more, '--', address(config, repo), f'{head}:refs/heads/{branch}', seconds=600)


def _seen(config, project, offered, chosen, folder):
    """What would go out, worked out from what GitHub has right now."""
    path, key = project.path, key_of(config)
    if not key:
        raise GitHubError('This server has no key of GitHub.')
    undo.ready(path)
    settings = projects.git(path, 'config', '--get-regexp', r'^(remote\..*\.(promisor|partialclonefilter)|extensions\.partialclone)$')
    if settings or any((path / '.git' / name).exists() for name in ('shallow', 'info/grafts')):
        raise GitHubError('This project does not have its whole history here, so it is not sent from here.')
    if projects.git(path, 'rev-parse', '--show-object-format') != 'sha1':
        raise GitHubError('Git keeps this project in a form that GitHub does not take.')
    remote, repo = remote_of(config, project)
    repo = repo or chosen
    if repo not in offered:
        raise GitHubError(f'The key does not reach {plain(repo, 120)}. Add it to the key on the page of GitHub.' if repo else 'Choose a repository first.')
    private = _ask(config, key, f'/repos/{repo}')[0].get('private') is True  # Asked now: the list may be ten minutes old.
    if not private and not config.github.public:
        raise GitHubError(f'{repo} is public, and this server only sends to private repositories. To allow it, run dch-runner github --public yes in its terminal.')
    head, branch = undo.line(path, 'rev-parse', '--verify', 'HEAD^{commit}'), undo.line(path, 'symbolic-ref', 'HEAD')
    if not branch.startswith('refs/heads/'):
        raise GitHubError('The project is not on any branch now. Solve it in its folder first.')
    branch = branch.removeprefix('refs/heads/')
    there = {}
    for row in _git(config, key, folder, 'ls-remote', '--heads', '--', address(config, repo))[1].splitlines():
        commit, _, name = row.partition('\t')
        if re.fullmatch(r'[0-9a-f]{40}', commit) and name.startswith('refs/heads/'):
            there[name.removeprefix('refs/heads/')] = commit
    tip = there.get(branch, '')
    if tip == head:
        raise GitHubError(f'Everything of {plain(branch, 80)} is already on GitHub.')
    checked = undo.run(path, 'cat-file', '--batch-check=%(objectname) %(objecttype)', given=''.join(f'{item}\n' for item in there.values()).encode())[1].splitlines()
    known = sorted({row.split(' ')[0] for row in checked if row.endswith(' commit')})
    if not remote and there and not known:
        raise GitHubError('That repository already has another project in it. Choose an empty one.')
    if tip and (tip not in known or undo.run(path, 'merge-base', '--is-ancestor', tip, head, allowed=(0, 1))[0]):
        raise GitHubError(f'GitHub has changes in {plain(branch, 80)} that are not here. Nothing was sent. Bring them first, in the folder of the project.')
    _pushed(config, key, folder, repo, head, branch, '--dry-run')  # Whether the key may write there, before asking the owner for anything.
    base = tip or (undo.run(path, 'merge-base', head, *known, allowed=(0, 1))[1].strip() if known else '')
    if there and not base:
        raise GitHubError('Nothing that GitHub has of this project is here, so it is not sent from here.')
    limits = '\n'.join([head, *(f'^{item}' for item in known)]).encode() + b'\n'
    going = undo.run(path, 'rev-list', '--stdin', given=limits)[1].split()
    log = undo.run(path, 'log', '-z', '--no-show-signature', f'--max-count={COMMITS}', '--format=%H%x00%an%x00%s', '--stdin', given=limits)[1].split('\0')
    commits = list(zip(log[::3], log[1::3], log[2::3]))
    try:
        found, names = leaks.look(path, head, known, base, branch)
    except (leaks.TooMuch, OSError, subprocess.TimeoutExpired) as error:
        raise GitHubError(f'{error} Send it from the terminal.' if isinstance(error, leaks.TooMuch) else 'It took too long to look for passwords in it.') from None
    seen = {'remote': remote, 'repo': repo, 'private': private, 'branch': branch, 'head': head, 'tip': tip, 'base': base, 'count': len(going), 'commits': commits, 'found': found, 'names': names}
    told = [repo, private, branch, head, tip, base, going, [[row['path'], row['line'], row['what'], row['sure']] for row in found]]
    return key, seen, sha256(json.dumps(told).encode('utf-8', 'surrogatepass')).hexdigest()


def look(config, project, offered, chosen):
    """What would go out, for the owner to read before deciding. It changes nothing, here or there."""
    path = project.path
    with _borrowed(config, project) as folder:
        _, seen, mark = _seen(config, project, offered, chosen, folder)
    base = seen['base'] or undo.line(path, 'hash-object', '-t', 'tree', '/dev/null')
    rows = undo.differences(path, base, seen['head'])
    sure = any(row['sure'] for row in seen['found'])
    shown = {} if sure else undo.patches(path, base, seen['head'], rows, clean=leaks.hide)
    passed = sorted(seen['names'] - set(rows))  # Added and removed later: the history still takes them there.
    automations = [name for name in undo.listed(path, 'ls-tree', '-r', '-z', '--name-only', seen['head'], '--', '.github/workflows')]

    def named(name):
        return undo.named(leaks.hide(name))
    return {'mark': mark, 'repo': seen['repo'], 'private': seen['private'], 'branch': leaks.hide(plain(seen['branch'], 200)), 'fresh': not seen['tip'], 'count': seen['count'],
            'runs': bool(automations), 'sure': sure, 'hidden': max(0, len(seen['found']) - leaks.SHOWN),
            'found': [{**row, 'path': named(row['path'])} for row in seen['found'][:leaks.SHOWN]],
            'commits': [{'id': commit, 'author': leaks.hide(plain(author, 80)), 'subject': leaks.hide(plain(subject, 200))} for commit, author, subject in seen['commits']],
            'passed': [{'path': named(name)} for name in passed[:COMMITS]], 'passed_more': max(0, len(passed) - COMMITS), 'more': max(0, len(rows) - undo.FILES),
            'files': [{'path': named(name), **row, 'patch': shown.get(name, ''), 'cut': sure or row.get('cut', False)} for name, row in list(rows.items())[:undo.FILES]]}


def send(config, project, offered, chosen, mark, checked=False):
    """Send exactly what was seen, or nothing."""
    with _borrowed(config, project) as folder:
        key, seen, now = _seen(config, project, offered, chosen, folder)
        if now != mark:
            raise GitHubError('Something has changed since you looked. Look at it again.')
        if any(row['sure'] for row in seen['found']):
            raise GitHubError('It has a key or a password in it. Nothing was sent.')
        if seen['found'] and not checked:
            raise GitHubError('Something in it looks like a password, and nobody said that they had looked at it. Nothing was sent.')
        _pushed(config, key, folder, seen['repo'], seen['head'], seen['branch'])
    remote = seen['remote'] or 'origin'
    try:  # It is there already. This only lets the history of the project say so.
        if not seen['remote']:
            undo.run(project.path, 'remote', 'add', remote, address(config, seen['repo']))
        undo.run(project.path, 'update-ref', f'refs/remotes/{remote}/{seen["branch"]}', seen['head'])
    except UndoError:
        pass
    return {'commit': seen['head'], 'count': seen['count']}


def attend_send(config, project, offered, order):
    """Look, or send what was seen. Returns what Office has to know."""
    try:
        chosen, mark = (order.get(name) if isinstance(order.get(name), str) else '' for name in ('repo', 'mark'))
        if order.get('do') is True:
            return {'done': send(config, project, offered, chosen, mark, order.get('checked') is True)}
        return {'seen': look(config, project, offered, chosen)}
    except (GitHubError, UndoError) as error:
        return {'error': plain(error)}
