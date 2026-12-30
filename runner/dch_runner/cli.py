"""dch-runner: configure this machine and work for a private Office."""
import argparse
from getpass import getpass, getuser
import json
import os
from pathlib import Path
import re
import shutil
import sys

from . import __version__, claude, jail, projects
from .config import NAME, ConfigError, check_folder, default_path, load
from .office import Office, OfficeError
from .worker import run

TEMPLATE = '''# Configuración del runner en este servidor. Guía: docs/CONFIGURATION.md
# Las rutas admiten ~ y variables de entorno. Se aplica sin reiniciar.

name = {name}
language = "español"        # idioma de las fichas

[office]
url = {url}
token_file = "token"        # junto a este archivo, permisos 600
poll_seconds = 5

[limits]
timeout_minutes = 15        # tiempo máximo de cada trabajo

[sandbox]
bwrap = "bwrap"
read_only = []              # rutas extra que el agente puede leer, por ejemplo un Node propio

# Una entrada por cuenta. "home" guarda su sesión, separada de las demás.
[[accounts]]
name = "personal"
provider = "claude"
home = "~/.config/claude-profiles/personal"
program = {program}
model = ""                  # vacío: el modelo por defecto de la cuenta

# Carpetas autorizadas. Añádelas con: dch-runner allow CARPETA
'''


def toml_text(value):
    """JSON strings are valid TOML basic strings for the text used here."""
    return json.dumps(str(value), ensure_ascii=False)


def write_private(path, text):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as file:
        file.write(text)


def init(path, options):
    token_path = path.parent / 'token'
    if path.exists() or token_path.exists():
        raise ConfigError(f'Ya existe una configuración en {path.parent}. Edítala o muévela antes.')
    if not NAME.fullmatch(options.name):
        raise ConfigError('--name solo admite letras, números, punto, guion y guion bajo.')
    token = (getpass('Token de Office: ') if sys.stdin.isatty() else sys.stdin.readline()).strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{32,128}', token):
        raise ConfigError('Ese token no tiene el formato que genera Office.')
    program = shutil.which('claude') or '~/.local/bin/claude'
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_private(token_path, token + '\n')
    write_private(path, TEMPLATE.format(name=toml_text(options.name), url=toml_text(options.office.rstrip('/')),
                                        program=toml_text(program)))
    try:
        load(path)
    except ConfigError:
        path.unlink()
        token_path.unlink()
        raise
    print(f'Creada {path}\nSiguiente: dch-runner allow CARPETA, dch-runner login personal, dch-runner doctor')


def allow(path, options):
    config = load(path)
    folder = Path(options.folder).expanduser().resolve()
    if not folder.is_dir():
        raise ConfigError(f'{folder} no es una carpeta.')
    if any(item.path == folder for item in config.folders):
        raise ConfigError(f'{folder} ya está autorizada.')
    check_folder(folder, [path.parent.resolve(), config.state_dir, *(item.home for item in config.accounts)])
    before = path.read_text(encoding='utf-8')
    name = options.name or folder.name
    path.write_text(before.rstrip('\n') + f'\n\n[[folders]]\nname = {toml_text(name)}\npath = {toml_text(folder)}\n',
                    encoding='utf-8')
    try:
        config = load(path)
    except ConfigError:
        path.write_text(before, encoding='utf-8')
        raise
    found = projects.discover([item for item in config.folders if item.path == folder])
    print(f'Autorizada {folder}. Repositorios: {", ".join(found) or "ninguno"}')


def scan(path, options):
    allowed = [item.path for item in load(path).folders] if path.exists() else []
    root = Path(options.folder).expanduser().resolve()
    for repository in projects.repositories(root, options.depth):
        inside = any(item == repository or item in repository.parents for item in allowed)
        print(('autorizado   ' if inside else 'sin permiso  ') + str(repository))


def login(path, options):
    config = load(path)
    account = next((item for item in config.accounts if item.name == options.account), None)
    if not account:
        raise ConfigError(f'No hay ninguna cuenta "{options.account}" en {path}.')
    code = claude.login(account)
    print('Sesión lista.' if claude.signed_in(config, account) else 'La cuenta sigue sin sesión.')
    return code


def doctor(path, options):
    """Check everything this machine needs, in the order it is needed."""
    healthy = True

    def report(name, problem=''):
        nonlocal healthy
        healthy = healthy and not problem
        print(('✔ ' if not problem else '✘ ') + name + (f': {problem}' if problem else ''))

    try:
        config = load(path)
    except ConfigError as error:
        report('Configuración', str(error))
        return 1
    report(f'Configuración ({path})')
    report('git', '' if shutil.which('git') else 'no está instalado')
    try:
        jail.check(config)
        report('Jaula: oculta los archivos privados')
    except jail.JailError as error:
        report('Jaula', str(error))
    for account in config.accounts:
        try:
            jail.program_path(account.program)
            ready = claude.signed_in(config, account)
            report(f'Cuenta {account.name}', '' if ready else f'ejecuta dch-runner login {account.name}')
        except jail.JailError as error:
            report(f'Cuenta {account.name}', str(error))
    if not config.accounts:
        report('Cuentas', 'no hay ninguna configurada')
    for folder in config.folders:
        count = len(list(projects.repositories(folder.path, folder.depth)))
        report(f'Carpeta {folder.name}: {count} repositorios' if count else f'Carpeta {folder.name}',
               '' if count else f'no hay repositorios git en {folder.path}')
    if not config.folders:
        report('Carpetas', 'autoriza alguna con dch-runner allow CARPETA')
    try:
        known_as = Office(config).post('hello/', {}).get('runner')
        report(f'Office ({config.office_url}) reconoce a {known_as}')
    except OfficeError as error:
        report('Office', str(error))
    return 0 if healthy else 1


def service(path, options):
    """Print a unit. Installing it is the administrator's decision."""
    print(f'''# Guárdalo como /etc/systemd/system/dch-runner-{getuser()}.service y, como administrador:
#   systemctl daemon-reload && systemctl enable --now dch-runner-{getuser()}
[Unit]
Description=Dev Coordination Hub runner ({getuser()})
After=network-online.target
Wants=network-online.target

[Service]
User={getuser()}
ExecStart={sys.executable} -m dch_runner --config {path} run
Restart=on-failure
RestartSec=10
TimeoutStopSec=60
MemoryMax={options.memory}

[Install]
WantedBy=multi-user.target''')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='dch-runner', description=__doc__)
    parser.add_argument('--version', action='version', version=__version__)
    parser.add_argument('--config', help='archivo de configuración (por defecto ~/.config/dch-runner/config.toml)')
    commands = parser.add_subparsers(dest='command', required=True)
    item = commands.add_parser('init', help='crea la configuración de este servidor')
    item.add_argument('--office', required=True, help='https://… de tu Office')
    item.add_argument('--name', required=True)
    item = commands.add_parser('scan', help='busca repositorios git')
    item.add_argument('folder', nargs='?', default='~')
    item.add_argument('--depth', type=int, default=2)
    item = commands.add_parser('allow', help='autoriza una carpeta')
    item.add_argument('folder')
    item.add_argument('--name')
    item = commands.add_parser('login', help='inicia sesión en una cuenta, en esta terminal')
    item.add_argument('account')
    commands.add_parser('doctor', help='comprueba este servidor')
    item = commands.add_parser('run', help='trabaja hasta que se detenga')
    item.add_argument('--once', action='store_true', help='una sola ronda')
    item = commands.add_parser('service', help='muestra una unidad de systemd')
    item.add_argument('--memory', default='4G')
    options = parser.parse_args(argv)
    path = Path(options.config).expanduser().absolute() if options.config else default_path()
    try:
        if options.command == 'run':
            return run(load(path), once=options.once)
        return {'init': init, 'scan': scan, 'allow': allow, 'login': login,
                'doctor': doctor, 'service': service}[options.command](path, options)
    except (ConfigError, OfficeError, jail.JailError) as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
