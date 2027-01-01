"""Start projects, or link ones that already exist, inside the one folder the owner chose for them. No AI here.

Office sends a name and, for a link, one of the entries this server offered. It never sends a path.
"""
import os
from pathlib import Path
import shutil
import subprocess

from . import projects, undo
from .agent import plain
from .config import NAME, ConfigError, check_folder

OFFERED = 200
IGNORED = '.env\n.env.*\n!.env.example\n__pycache__/\n.venv/\nnode_modules/\n*.sqlite3\n'


class PlaceError(Exception):
    """Something the owner can understand and solve."""


def _allowed(config, path):
    """A repository of its own that shares nothing with the runner's private folders."""
    try:
        check_folder(path, config.private)
    except ConfigError:
        return False
    return (path / '.git').exists()


def links(config):
    """Links the projects folder has to repositories somewhere else. Links anywhere else are never followed."""
    if not config.places:
        return {}
    folder = config.places.folder
    try:
        found = sorted(item for item in folder.path.iterdir() if item.is_symlink() and item.name not in projects.SKIP)
    except OSError:
        return {}
    paths = {f'{folder.name}/{item.name}': Path(os.path.realpath(item)) for item in found if not item.name.startswith('.')}
    return {key: path for key, path in paths.items() if key.isprintable() and len(key) <= 200 and _allowed(config, path)}


def discover(config):
    """Every project Office may see on this server."""
    return {**{key: projects.describe(key, path) for key, path in links(config).items()}, **projects.discover(config.folders)}


def changeable(config):
    """The projects Office may ask to change: the ones that live in the projects folder. A link leads to somewhere else."""
    return {key: item for key, item in projects.discover([config.places.folder]).items() if undo.own(item)} if config.places else {}


def existing(config):
    """Repositories Office may ask to link: the ones under the folders named in the file that it does not see yet."""
    if not config.places:
        return {}
    seen, found = [folder.path for folder in config.folders] + list(links(config).values()), {}
    for root in config.places.existing:
        for path in projects.repositories(root, 2):
            name = path.name if path == root else path.relative_to(root).as_posix()
            if (len(found) < OFFERED and name.isprintable() and len(name) <= 200 and name not in found and _allowed(config, path)
                    and not any(item == path or item in path.parents for item in seen)):
                found[name] = path
    return found


def target(config, name):
    """Where a new project would go. This host makes the path, never Office."""
    if not config.places:
        raise PlaceError('This server has no projects folder.')
    if not isinstance(name, str) or not NAME.fullmatch(name) or name in projects.SKIP:
        raise PlaceError('That name is not valid.')
    place = config.places.folder.path / name
    if os.path.lexists(place):
        raise PlaceError(f'There is already something called {name} in the projects folder.')
    return place


def _git(path, *args):
    line = [*projects.GIT, '-c', 'commit.gpgsign=false']
    if args[0] == 'commit' and not projects.git(path, 'config', 'user.email'):
        line += ['-c', 'user.name=Dev Office', '-c', 'user.email=office@localhost']
    try:
        result = subprocess.run([*line, '-C', str(path), *args], env={**os.environ, **projects.GIT_ENV}, capture_output=True,
                                text=True, errors='replace', timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise PlaceError(plain(error)) from None
    if result.returncode:
        raise PlaceError(f'Git could not start the project: {plain(result.stderr)}')


def create(config, name, about):
    """A folder with a README and its first commit, so that agents can work on it at once."""
    place = target(config, name)
    try:
        place.mkdir(0o700)  # Other people may use this computer.
    except OSError as error:
        raise PlaceError(f'The folder could not be created: {error.strerror}.') from None
    try:
        (place / 'README.md').write_text(f'# {name}\n\n{about.strip() or "Not described yet."}\n', encoding='utf-8')
        (place / '.gitignore').write_text(IGNORED, encoding='utf-8')
        _git(place, 'init', '-q', '--template=', '-b', 'main')
        _git(place, 'add', 'README.md', '.gitignore')
        _git(place, 'commit', '-q', '-m', 'Start the project')
    except (PlaceError, OSError, UnicodeError) as error:
        shutil.rmtree(place, ignore_errors=True)  # Only what this call has just made.
        raise error if isinstance(error, PlaceError) else PlaceError(plain(error)) from None


def link(config, name, source):
    """Join a repository that already exists. It stays where it is."""
    place, path = target(config, name), existing(config).get(source)
    if not path:
        raise PlaceError('That project is no longer on the list of this server.')
    try:
        place.symlink_to(path)
    except OSError as error:
        raise PlaceError(f'The link could not be created: {error.strerror}.') from None


def arrange(config, order):
    """Do what Office asks and return the problem, or an empty string."""
    try:
        name, about, source = (order.get(key) for key in ('name', 'about', 'source'))
        if order.get('kind') == 'link':
            link(config, name, source)
        elif order.get('kind') == 'new' and isinstance(about, str) and len(about) <= 2000:
            create(config, name, about)
        else:
            raise PlaceError('Office asked for something this runner does not accept.')
    except PlaceError as error:
        return plain(error)
    return ''
