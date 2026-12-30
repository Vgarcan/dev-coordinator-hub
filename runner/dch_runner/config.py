"""Read and validate the runner's only configuration file.

This file, on the host, decides which folders and accounts exist. Office can only
choose among them, so a mistake or an intruder on the web cannot widen access.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat
import tomllib
from urllib.parse import urlsplit

NAME = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,39}')
PROVIDERS = ('claude',)


class ConfigError(Exception):
    """A problem the person editing the file can fix."""


@dataclass(frozen=True)
class Folder:
    name: str
    path: Path
    depth: int


@dataclass(frozen=True)
class Account:
    name: str
    provider: str
    home: Path
    program: str
    model: str


@dataclass(frozen=True)
class Config:
    path: Path
    name: str
    office_url: str
    token: str
    folders: tuple
    accounts: tuple
    language: str
    timeout_minutes: int
    poll_seconds: int
    bwrap: str
    read_only: tuple
    state_dir: Path


def default_path():
    chosen = os.environ.get('DCH_RUNNER_CONFIG')
    if chosen:
        return Path(chosen).expanduser().absolute()
    base = os.environ.get('XDG_CONFIG_HOME') or '~/.config'
    return Path(base).expanduser() / 'dch-runner/config.toml'


def _table(data, where, allowed):
    if not isinstance(data, dict):
        raise ConfigError(f'{where}: se esperaba una tabla.')
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        raise ConfigError(f'{where}: opción desconocida: {", ".join(unknown)}.')
    return data


def _get(data, where, key, kind, default=None):
    value = data.get(key, default)
    if value is None:
        raise ConfigError(f'{where}: falta "{key}".')
    if type(value) is not kind:
        raise ConfigError(f'{where}: "{key}" tiene un tipo incorrecto.')
    return value


def _number(data, where, key, default, low, high):
    value = _get(data, where, key, int, default)
    if not low <= value <= high:
        raise ConfigError(f'{where}: "{key}" debe estar entre {low} y {high}.')
    return value


def _name(value, where):
    if not NAME.fullmatch(value):
        raise ConfigError(f'{where}: el nombre "{value}" solo admite letras, números, punto, guion y guion bajo.')
    return value


def _path(value, base):
    path = Path(os.path.expandvars(value)).expanduser()
    return Path(os.path.realpath(path if path.is_absolute() else base / path))


def private_text(path, what):
    try:
        if stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise ConfigError(f'{what} ({path}) debe tener permisos 600.')
        return path.read_text(encoding='utf-8').strip()
    except OSError as error:
        raise ConfigError(f'No se puede leer {what} ({path}): {error.strerror}.') from None


def _unique(items, what):
    names = [item.name for item in items]
    repeated = {name for name in names if names.count(name) > 1}
    if repeated:
        raise ConfigError(f'{what} con nombre repetido: {", ".join(sorted(repeated))}.')
    return tuple(items)


def check_folder(path, protected):
    """Reject folders wide enough to hand over credentials or the whole account."""
    home = Path(os.path.realpath(Path.home()))
    if path == home or path in home.parents:
        raise ConfigError(f'{path} es demasiado amplia. Autoriza cada proyecto: "dch-runner scan" los lista.')
    for item in protected:
        if path == item or path in item.parents or item in path.parents:
            raise ConfigError(f'{path} contiene o comparte la carpeta privada {item}. Elige otra.')


def load(path=None):
    path = Path(path).expanduser().absolute() if path else default_path()
    base = path.parent
    try:
        data = tomllib.loads(private_text(path, 'La configuración'))
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f'{path} no es TOML válido: {error}.') from None
    _table(data, 'Configuración', ('name', 'language', 'state_dir', 'office', 'limits', 'sandbox', 'folders', 'accounts'))

    office = _table(data.get('office', {}), '[office]', ('url', 'token_file', 'poll_seconds'))
    url = _get(office, '[office]', 'url', str).rstrip('/')
    parts = urlsplit(url)
    local = parts.hostname in ('127.0.0.1', 'localhost', '::1')
    if not parts.hostname or parts.scheme not in ('https', 'http') or (parts.scheme == 'http' and not local):
        raise ConfigError('[office]: "url" debe empezar por https://.')

    limits = _table(data.get('limits', {}), '[limits]', ('timeout_minutes',))
    sandbox = _table(data.get('sandbox', {}), '[sandbox]', ('bwrap', 'read_only'))
    state_home = os.environ.get('XDG_STATE_HOME') or '~/.local/state'
    state_dir = _path(_get(data, 'Configuración', 'state_dir', str, f'{state_home}/dch-runner'), base)

    accounts = []
    for number, row in enumerate(_get(data, 'Configuración', 'accounts', list, []), 1):
        where = f'[[accounts]] n.º {number}'
        _table(row, where, ('name', 'provider', 'home', 'program', 'model'))
        name = _name(_get(row, where, 'name', str), where)
        provider = _get(row, where, 'provider', str)
        if provider not in PROVIDERS:
            raise ConfigError(f'{where}: proveedor "{provider}" no disponible. Por ahora: {", ".join(PROVIDERS)}.')
        accounts.append(Account(
            name=name, provider=provider,
            home=_path(_get(row, where, 'home', str, f'~/.config/{provider}-profiles/{name}'), base),
            program=_get(row, where, 'program', str, provider),
            model=_get(row, where, 'model', str, ''),
        ))

    protected = [Path(os.path.realpath(base)), state_dir, *(account.home for account in accounts)]
    folders = []
    for number, row in enumerate(_get(data, 'Configuración', 'folders', list, []), 1):
        where = f'[[folders]] n.º {number}'
        _table(row, where, ('name', 'path', 'depth'))
        folder = _path(_get(row, where, 'path', str), base)
        check_folder(folder, protected)
        folders.append(Folder(
            name=_name(_get(row, where, 'name', str, folder.name), where), path=folder,
            depth=_number(row, where, 'depth', 2, 0, 5),
        ))

    read_only = _get(sandbox, '[sandbox]', 'read_only', list, [])
    if not all(isinstance(item, str) for item in read_only):
        raise ConfigError('[sandbox]: "read_only" debe ser una lista de rutas.')
    extra = tuple(_path(item, base) for item in read_only)
    for item in extra:
        check_folder(item, protected)

    token_file = _path(_get(office, '[office]', 'token_file', str, 'token'), base)
    return Config(
        path=path, name=_name(_get(data, 'Configuración', 'name', str), 'Configuración'),
        office_url=url, token=private_text(token_file, 'El token'),
        folders=_unique(folders, 'Carpetas'), accounts=_unique(accounts, 'Cuentas'),
        language=_get(data, 'Configuración', 'language', str, 'español'),
        timeout_minutes=_number(limits, '[limits]', 'timeout_minutes', 15, 1, 240),
        poll_seconds=_number(office, '[office]', 'poll_seconds', 5, 1, 60),
        bwrap=_get(sandbox, '[sandbox]', 'bwrap', str, 'bwrap'), read_only=extra, state_dir=state_dir,
    )
