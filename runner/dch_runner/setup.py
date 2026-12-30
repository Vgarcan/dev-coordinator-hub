"""Install this machine with a few questions: pair, choose folders, sign in, keep running."""
import getpass
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time

from . import jail, projects, providers
from .config import NAME, ConfigError, check_folder, check_url, load, toml_text
from .office import Office, OfficeError

UNIT = 'dch-runner.service'
PAIR_MINUTES = 15

TEMPLATE = '''# Configuración del runner en este servidor. Guía: docs/CONFIGURATION.md
# Las rutas admiten ~ y variables de entorno. Se aplica sin reiniciar.
# Las cuentas, los modelos y los agentes se gestionan en Office.

name = {name}
language = "español"        # idioma por defecto

[office]
url = {url}
token_file = "token"        # junto a este archivo, permisos 600
poll_seconds = 5
web_accounts = true         # false: solo valen las cuentas de este archivo

[limits]
timeout_minutes = 30        # máximo por trabajo. Office puede bajarlo, no subirlo

[sandbox]
bwrap = "bwrap"
read_only = []              # rutas extra que el agente puede leer

# Zona permitida: Office solo puede activar proyectos de estas carpetas.
'''


def write_private(path, text):
    """Replace a private file in one step, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    draft = path.with_name(path.name + '.new')
    draft.unlink(missing_ok=True)
    with os.fdopen(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as file:
        file.write(text)
    draft.replace(path)


def pair(url, name, wait=3):
    """Offer a new token and wait until the owner types the code shown here in Office."""
    token = secrets.token_urlsafe(32)
    office = Office(url, token)
    code = str(office.post('pair/', {'name': name}).get('code'))
    print(f'\nEscribe este código en Office, en Ajustes, dentro de «Añadir servidor»:\n\n    {code}\n\n'
          f'Este servidor aparecerá como «{name}». Esperando…', flush=True)
    deadline = time.monotonic() + PAIR_MINUTES * 60
    while time.monotonic() < deadline:
        time.sleep(wait)
        try:
            office.post('hello/', {})
            print('Conectado con Office.')
            return token
        except OfficeError as error:
            if error.status not in (401, None):
                raise
    raise ConfigError('El código ha caducado. Vuelve a empezar.')


def create(path, url, name, token):
    write_private(path.parent / 'token', token + '\n')
    write_private(path, TEMPLATE.format(name=toml_text(name), url=toml_text(url)))
    return load(path)


def append(path, block):
    """Add a block to the file. It stays as it was if the result is not valid."""
    before = path.read_text(encoding='utf-8')
    write_private(path, before.rstrip('\n') + '\n\n' + block)
    try:
        return load(path)
    except ConfigError:
        write_private(path, before)
        raise


def add_folder(path, folder, name=None):
    config = load(path)
    try:
        folder = Path(folder).expanduser().resolve()
    except RuntimeError:
        raise ConfigError(f'{folder}: ese usuario no existe.') from None
    if not folder.is_dir():
        raise ConfigError(f'{folder} no es una carpeta.')
    if any(item.path == folder for item in config.folders):
        raise ConfigError(f'{folder} ya está autorizada.')
    check_folder(folder, [path.parent.resolve(), config.state_dir, *(item.home for item in config.accounts)])
    if not name:
        name = base = re.sub(r'[^a-zA-Z0-9_.-]+', '-', folder.name).strip('-._')[:36] or 'proyecto'
        number = 2
        while any(item.name == name for item in config.folders):
            name, number = f'{base}-{number}', number + 1
    config = append(path, f'[[folders]]\nname = {toml_text(name)}\npath = {toml_text(folder)}\n')
    return list(projects.discover([item for item in config.folders if item.path == folder]))


def choose_folders(path):
    found = list(projects.repositories(Path.home().resolve(), 2))
    print('\n¿Qué puede ver Office en este servidor? Los proyectos que elijas aparecerán apagados en Ajustes.')
    for number, repository in enumerate(found, 1):
        print(f'{number:>4}  {repository}')
    print('También vale la ruta de una carpeta con varios proyectos: los nuevos aparecerán solos.')
    for item in input('Números o rutas, separados por comas: ').split(','):
        item = item.strip()
        if not item:
            continue
        folder = found[int(item) - 1] if item.isdigit() and 0 < int(item) <= len(found) else item
        try:
            print(f'  {folder}: {", ".join(add_folder(path, folder)) or "sin repositorios todavía"}')
        except ConfigError as error:
            print(f'  {error}')


def sign_in(path):
    """Offer the sign-ins that only this terminal can do."""
    config = load(path)
    try:
        rows = Office(config.office_url, config.token).post('hello/', {}).get('accounts')
    except OfficeError:
        rows = None
    config = config.with_web_accounts(rows)
    if not config.accounts and shutil.which(os.path.expanduser(config.program('claude'))):
        name = input('\nPara conectar tu cuenta de Claude, ponle un nombre, por ejemplo personal (Enter: ahora no): ').strip()
        if name:
            config = append(path, f'[[accounts]]\nname = {toml_text(name)}\nprovider = "claude"\n')
            providers.login(config.accounts[0])
        return
    for account in config.accounts:
        if (providers.of(account).SIGN_IN_FROM_OFFICE or not shutil.which(os.path.expanduser(account.program))
                or providers.signed_in(config, account)):
            continue
        if input(f'\n¿Iniciar sesión ahora en la cuenta «{account.name}»? [s/N] ').strip().lower() == 's':
            providers.login(account)


def unit(path, default):
    chosen = '' if path == default else ' --config "{}"'.format(str(path).replace('%', '%%'))
    program = sys.executable.replace('%', '%%')
    return f'''[Unit]
Description=Dev Coordination Hub runner
StartLimitIntervalSec=0

[Service]
ExecStart="{program}" -m dch_runner{chosen} run
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
Restart=on-failure
RestartSec=10
TimeoutStopSec=60
MemoryMax=4G

[Install]
WantedBy=default.target
'''


def install_service(path, default):
    """Keep the runner working after closing the session. It needs no administrator."""
    folder = Path(os.environ.get('XDG_CONFIG_HOME') or '~/.config').expanduser() / 'systemd/user'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / UNIT).write_text(unit(path, default), encoding='utf-8')
    for command in (['loginctl', 'enable-linger', getpass.getuser()], ['systemctl', '--user', 'daemon-reload'],
                    ['systemctl', '--user', 'enable', UNIT], ['systemctl', '--user', 'restart', UNIT]):
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=90)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ConfigError(f'No se pudo crear el servicio: {error}. Usa dch-runner run.') from None
        if result.returncode:
            raise ConfigError(f'No se pudo crear el servicio ({" ".join(command)}): {result.stderr.strip()[-200:]}')
    print('El runner queda en marcha y arrancará con el servidor.')


def setup(path, options, default):
    """Everything in one go. Repeating it updates the service and keeps the settings."""
    if not sys.stdin.isatty():
        raise ConfigError('La instalación hace preguntas: ejecútala en una terminal.')
    if not path.exists():
        if not options.office:
            raise ConfigError('Falta --office con la dirección de tu Office.')
        url = check_url(options.office)
        name = options.name or re.sub(r'[^a-zA-Z0-9_-]+', '-', socket.gethostname().split('.')[0]).strip('-_')[:40]
        if not NAME.fullmatch(name):
            raise ConfigError('Elige un nombre con --name: letras, números, guion y guion bajo.')
        create(path, url, name, pair(url, name))
    if not load(path).folders:
        choose_folders(path)
    try:
        sign_in(path)
    except (ConfigError, jail.JailError) as error:
        print(f'La cuenta queda pendiente: {error}')
    install_service(path, default)
