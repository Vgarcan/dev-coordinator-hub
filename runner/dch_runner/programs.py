"""The agents' own copies of the official programs, apart from the ones used in the terminal.

Only the owner of this server installs one, from its terminal: `dch-runner update`. Office can see which ones there are
and ask for one thing, to use again the copy from before. That copy is already here and was checked when it arrived.
"""
from contextlib import contextmanager
from dataclasses import replace
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import tarfile
import tempfile
from urllib.error import URLError
from urllib.request import Request, urlopen

from . import jail, providers
from .agent import NoUsage
from .config import PIECES, PROVIDERS, own_copies

VERSION = re.compile(r'\d{1,5}(\.\d{1,6}){2}(-[0-9A-Za-z.]{1,24})?', re.A)
DIGEST = re.compile(r'[0-9a-f]{64}')
OPTION = re.compile(r'--[a-z][a-z-]+')
LARGEST = 2 << 30
CLAUDE = 'https://downloads.claude.ai/claude-code-releases'
CODEX = 'https://releases.openai.com/codex'
# Where each program explains the options this runner gives it.
HELP = {'claude': ['--help'], 'codex': ['exec', '--help']}
TITLES = {'claude': 'Claude', 'codex': 'Codex'}


class UpdateError(Exception):
    """Something stopped an update. The program in use has not changed."""


def order(version):
    """To know which of two versions is newer. One marked as a trial comes before the final one."""
    number, _, trial = version.partition('-')
    return tuple(int(part) if part.isdigit() else 0 for part in number.split('.')), not trial


def newer(version, than):
    return bool(version) and bool(than) and order(version) > order(than)


def download(url, limit, to=None):
    """Read from the provider's own site. Returns the text, or the SHA-256 of what it saved in `to`."""
    digest, size, parts = hashlib.sha256(), 0, []
    try:
        with urlopen(Request(url, headers={'User-Agent': 'runner/1'}), timeout=30) as answer:
            if not answer.url.startswith('https://'):
                raise UpdateError(f'{url} sent this server to an address that is not safe.')
            while block := answer.read(1 << 20):
                size += len(block)
                if size > limit:
                    raise UpdateError(f'{url} is larger than expected.')
                digest.update(block)
                to.write(block) if to else parts.append(block)
    except (URLError, OSError, ValueError) as error:
        raise UpdateError(f'{url} could not be read: {getattr(error, "reason", error)}') from None
    return digest.hexdigest() if to else b''.join(parts).decode('utf-8', 'replace')


def machine():
    found = {'x86_64': ('x64', 'x86_64'), 'amd64': ('x64', 'x86_64'), 'aarch64': ('arm64', 'aarch64'), 'arm64': ('arm64', 'aarch64')}.get(platform.machine().lower())
    if platform.system() != 'Linux' or not found:
        raise UpdateError('There is no program for this kind of computer.')
    return found


def described(url):
    try:
        data = json.loads(download(url, 8 << 20))
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise UpdateError(f'{url} did not answer as expected.')
    return data


def latest(name):
    """The newest version its provider recommends. For Claude, the stable channel: about a week old and without the bad ones."""
    if name == 'claude':
        version = download(f'{CLAUDE}/stable', 200).strip()
    else:
        version = str(described(f'{CODEX}/channels/latest').get('tag_name')).removeprefix('rust-v')
    if not VERSION.fullmatch(version):
        raise UpdateError(f'The provider of {TITLES[name]} did not say which version is the newest.')
    return version


def source(name, version, piece=None):
    """Where a version is and the SHA-256 it must have, both from the provider. None when that version has no such piece."""
    short, long = machine()
    if name == 'claude':
        kind = f'linux-{short}' + ('-musl' if any(Path('/lib').glob('libc.musl-*.so.1')) else '')
        rows = described(f'{CLAUDE}/{version}/manifest.json').get('platforms')
        row = rows.get(kind) if isinstance(rows, dict) else None
        digest, url = row.get('checksum') if isinstance(row, dict) else None, f'{CLAUDE}/{version}/{kind}/claude'
    else:
        asset = f'{piece or name}-{long}-unknown-linux-musl.tar.gz'
        rows = described(f'{CODEX}/releases/{version}/release.json').get('assets')
        digest = next((str(row.get('digest')).removeprefix('sha256:') for row in rows if isinstance(row, dict) and row.get('name') == asset), None) if isinstance(rows, list) else None
        url = f'{CODEX}/releases/{version}/{asset}'
        if piece and isinstance(rows, list) and not any(isinstance(row, dict) and row.get('name') == asset for row in rows):
            return None
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise UpdateError(f'The provider does not say how to check {TITLES[name]} {version}.')
    return url, digest


def fetch(name, version, folder, piece=None):
    """Bring the program of one version into `folder`, or one of its pieces, checked against what its provider says."""
    found = source(name, version, piece)
    if not found:
        return None
    url, digest = found
    if shutil.disk_usage(folder).free < LARGEST:
        raise UpdateError('There is not enough space on the disk.')
    program = folder / (piece or name)
    with tempfile.TemporaryFile(dir=folder) as packed, open(program, 'wb') as out:
        if download(url, LARGEST, out if name == 'claude' else packed) != digest:
            raise UpdateError(f'{TITLES[name]} {version} did not arrive as its provider made it. It was thrown away.')
        if name == 'codex':
            packed.seek(0)
            try:
                with tarfile.open(fileobj=packed, mode='r:gz') as archive:
                    # Copy the bytes of its only program. Nothing in the archive decides a name or a place here.
                    file = next((item for item in archive if item.isfile() and Path(item.name).name.startswith('codex')), None)
                    if not file or file.size > LARGEST:
                        raise UpdateError(f'Codex {version} did not come with its program.')
                    shutil.copyfileobj(archive.extractfile(file), out)
            except (tarfile.TarError, EOFError) as error:
                raise UpdateError(f'Codex {version} could not be opened: {error}') from None
    program.chmod(0o755)
    return program


def probe(config):
    """An empty account, to ask a program what it can do."""
    folder = config.state_dir / 'probe'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return folder


def missing(config, name, program):
    """The pieces this program would start and are not beside it. An earlier version does not know them, so it needs none."""
    lost = [piece for piece in PIECES[name] if not (Path(program).parent / piece).is_file()]
    if not lost:
        return []
    try:
        known = jail.ask(config, str(program), ['features', 'list'], probe(config), providers.MODULES[name].environment()).stdout
    except jail.JailError:
        return []
    return [piece for piece in lost if piece.removeprefix(f'{name}-').replace('-', '_') in known.split()]


def complete(config, name, folder, version, say):
    """Bring the pieces that a copy of the agents lacks. Returns whether there was any."""
    lost = missing(config, name, folder / version / name)
    with tempfile.TemporaryDirectory(dir=folder, prefix='.new-') as fresh:
        found = [piece for piece in lost if fetch(name, version, Path(fresh), piece)]
        for piece in found:
            os.replace(Path(fresh) / piece, folder / version / piece)
    if found:
        say(f'{TITLES[name]}: {version} has {" and ".join(found)} now. Its newer models need it to run commands.')
    return bool(found)


def version_of(config, name, program):
    try:
        words = jail.ask(config, str(program), ['--version'], probe(config), providers.MODULES[name].environment()).stdout.split()
    except jail.JailError:
        return ''
    return next((word for word in words if VERSION.fullmatch(word)), '')


def options(config, name, program):
    result = jail.ask(config, str(program), HELP[name], config.state_dir / 'probe', providers.MODULES[name].environment())
    return set(OPTION.findall(result.stdout))


def used_options(name):
    """The options this runner gives the program, taken from its own code."""
    job = type('Job', (), {'kind': 'ask', 'model': 'x', 'effort': 'x', 'office': None, 'pictures': ((1, True),), 'works': True, 'work': {'given': {'NAME': 'x'}}})
    account = type('Account', (), {'model': ''})
    return {word for word in (word.split('=')[0] for word in providers.MODULES[name].arguments(account, job)) if OPTION.fullmatch(word)}


def prove(config, name, old, new, version):
    """Try a program before any agent uses it. Yields what was checked and what is wrong with it. No model takes part."""
    module = providers.MODULES[name]
    found = version_of(config, name, new)
    yield 'It starts', '' if found == version else f'it says it is version {found or "unknown"}'
    if found != version:
        return
    if PIECES[name]:
        lost = missing(config, name, new)
        yield 'It has every piece', '' if not lost else f'{", ".join(lost)} did not come with it'
    lost = used_options(name) & options(config, name, old) - options(config, name, new) if old else set()
    yield 'It understands what the agents need', '' if not lost else f'it does not have {", ".join(sorted(lost))}'
    if old and module.models(config, str(old), config.state_dir / 'probe'):
        yield 'It lists its models', '' if module.models(config, str(new), config.state_dir / 'probe') else 'it does not'
    for account in config.accounts:
        if account.provider != name or not (old and providers.signed_in(config, replace(account, program=str(old)))):
            continue
        trial = replace(account, program=str(new))
        ready = providers.signed_in(config, trial)
        yield f'Account {account.name} is signed in', '' if ready else 'it is not'
        if ready:
            yield f'Account {account.name} says how much is used', still_measured(config, account, old, trial)


def still_measured(config, account, old, trial):
    module = providers.of(account)
    try:
        if module.usage(config, trial):
            return ''
    except NoUsage:
        return 'asking would use a model'
    try:
        return 'it does not any more' if module.usage(config, replace(account, program=str(old))) else ''
    except NoUsage:
        return ''


def in_use(config, name):
    """The program the agents run now, their own copy or the one of the terminal. None when there is none."""
    program = next((account.program for account in config.accounts if account.provider == name), config.program(name))
    try:
        return jail.program_path(program)
    except jail.JailError:
        return None


@contextmanager
def alone(config, name):
    """One change at a time, whether it comes from the terminal or from Office."""
    folder = config.state_dir / 'programs' / name
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(folder / '.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield folder


def point(folder, link, version):
    """Move a link at once: whoever starts an agent finds the old program or the new one."""
    fresh = folder / f'.{link}'
    fresh.unlink(missing_ok=True)
    fresh.symlink_to(version)
    os.replace(fresh, folder / link)


def change(folder, now, before):
    """Use `now`, and keep `before` to go back to it. Any other copy goes away."""
    if before:
        point(folder, 'previous', before)
    point(folder, 'current', now)
    for item in folder.iterdir():
        if item.is_dir() and not item.is_symlink() and VERSION.fullmatch(item.name) and item.name not in (now, before):
            shutil.rmtree(item, ignore_errors=True)


def keep(config, folder, name, program, version):
    """Copy the program of the terminal, so that an update there no longer reaches the agents."""
    with tempfile.TemporaryDirectory(dir=folder, prefix='.new-') as fresh:
        shutil.copyfile(program, Path(fresh) / name)
        (Path(fresh) / name).chmod(0o755)
        for piece in PIECES[name]:
            if (Path(program).parent / piece).is_file():
                shutil.copy(Path(program).parent / piece, Path(fresh) / piece)
        if version_of(config, name, Path(fresh) / name) != version:
            return False  # It needs other files beside it.
        place(Path(fresh), folder / version)
    change(folder, version, None)
    return True


def place(fresh, to):
    shutil.rmtree(to, ignore_errors=True)
    to.mkdir(mode=0o700)
    for item in fresh.iterdir():
        os.replace(item, to / item.name)


def update(config, name, wanted=None, say=print):
    """Install one version for the agents. Returns False when there was nothing to do."""
    if wanted and not VERSION.fullmatch(wanted):
        raise UpdateError('A version looks like 1.2.3.')
    title = TITLES[name]
    with alone(config, name) as folder:
        old = in_use(config, name)
        now = version_of(config, name, old) if old else ''
        version = wanted or latest(name)
        if old and not own_copies(config.state_dir, name)[0] and now and keep(config, folder, name, old, now):
            old = folder / now / name
            say(f'{title}: the agents have their own copy of {now} now. The one of your terminal is apart.')
        if now and (version == now or not wanted and not newer(version, now)):
            if own_copies(config.state_dir, name)[0] == now and complete(config, name, folder, now, say):
                return True
            say(f'{title}: {now} is already in use.' if wanted else f'{title}: {now} is the newest one.')
            return False
        own, before = own_copies(config.state_dir, name)
        if version == before:  # It is already here, from before going back.
            complete(config, name, folder, before, say)
            change(folder, before, own)
            say(f'{title}: the agents use {version} again.')
            return True
        say(f'{title}: bringing {version} from its provider…')
        with tempfile.TemporaryDirectory(dir=folder, prefix='.new-') as fresh:
            program = fetch(name, version, Path(fresh))
            for piece in PIECES[name]:
                fetch(name, version, Path(fresh), piece)
            problems = 0
            for what, problem in prove(config, name, old, program, version):
                say(f'  {"✘" if problem else "✔"} {what}' + (f': {problem}' if problem else ''))
                problems += bool(problem)
            if problems:
                raise UpdateError(f'{title} {version} was not installed.' + (f' The agents still use {now}.' if now else ''))
            place(Path(fresh), folder / version)
        change(folder, version, own)
        say(f'{title}: the agents use {version} from now on.' + (f' To go back to {own}: dch-runner back {name}' if own else ''))
        return True


def back(config, name, wanted=None):
    """Use again the copy from before. The one in use now becomes the one from before, so it can be undone."""
    with alone(config, name) as folder:
        now, before = own_copies(config.state_dir, name)
        if wanted and wanted == now:
            return now
        if not before or (wanted and wanted != before):
            raise UpdateError(f'There is no earlier copy of {TITLES[name]} here.')
        if version_of(config, name, folder / before / name) != before:
            raise UpdateError(f'The copy of {TITLES[name]} {before} does not start.')
        change(folder, before, now)
        return before


def state(config, name, known=''):
    """What Office shows of a program beside its version."""
    now, before = own_copies(config.state_dir, name)
    return {'own': bool(now), 'previous': before, 'latest': known}


assert set(HELP) == set(TITLES) == set(PROVIDERS)
