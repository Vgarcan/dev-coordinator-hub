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

TEMPLATE = '''# Runner configuration for this server. Guide: docs/CONFIGURATION.md
# Paths accept ~ and environment variables. Changes apply without a restart.
# Accounts, models and agents are managed in Office.

name = {name}
language = "English"        # default language of the answers

[office]
url = {url}
token_file = "token"        # next to this file, permissions 600
poll_seconds = 5
web_accounts = true         # false: only the accounts in this file count

[limits]
timeout_minutes = 30        # maximum per request. Office can lower it, not raise it

[sandbox]
bwrap = "bwrap"
read_only = []              # extra paths the agent may read

# Allowed folders: Office can only enable projects inside them.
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
    print(f'\nType this code in Office, in Settings, under "Add server":\n\n    {code}\n\n'
          f'This server will appear as "{name}". Waiting…', flush=True)
    deadline = time.monotonic() + PAIR_MINUTES * 60
    while time.monotonic() < deadline:
        time.sleep(wait)
        try:
            office.post('hello/', {})
            print('Connected to Office.')
            return token
        except OfficeError as error:
            if error.status not in (401, None):
                raise
    raise ConfigError('The code has expired. Start again.')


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
        raise ConfigError(f'{folder}: that user does not exist.') from None
    if not folder.is_dir():
        raise ConfigError(f'{folder} is not a folder.')
    if any(item.path == folder for item in config.folders):
        raise ConfigError(f'{folder} is already allowed.')
    check_folder(folder, [path.parent.resolve(), config.state_dir, *(item.home for item in config.accounts)])
    if not name:
        name = base = re.sub(r'[^a-zA-Z0-9_.-]+', '-', folder.name).strip('-._')[:36] or 'project'
        number = 2
        while any(item.name == name for item in config.folders):
            name, number = f'{base}-{number}', number + 1
    config = append(path, f'[[folders]]\nname = {toml_text(name)}\npath = {toml_text(folder)}\n')
    return list(projects.discover([item for item in config.folders if item.path == folder]))


def projects_folder(path, folder, existing=()):
    """Choose where Office may start projects. The folder is created and allowed when it is not yet."""
    folder = Path(folder).expanduser().absolute()
    try:
        folder.mkdir(exist_ok=True)
    except OSError as error:
        raise ConfigError(f'{folder} could not be created: {error.strerror}.') from None
    folder = folder.resolve()
    if (folder / '.git').exists():
        raise ConfigError(f'{folder} is a project itself. Choose a folder that contains projects.')
    if not any(item.path == folder for item in load(path).folders):
        add_folder(path, folder)
    name = next(item.name for item in load(path).folders if item.path == folder)
    for item in existing:
        if not Path(item).expanduser().is_dir():
            raise ConfigError(f'{item} is not a folder.')
    before = path.read_text(encoding='utf-8')
    rest = re.sub(r'(?m)^\[projects\][^\n]*\n(?:(?!\[)[^\n]*(?:\n|\Z))*', '', before)
    roots = ', '.join(toml_text(Path(item).expanduser().resolve()) for item in existing)
    # Saying no to the keys of projects is a decision of its own, so choosing the folder again does not undo it.
    places = load(path).places
    closed = 'keys = false\n' if places and not places.keys else ''
    write_private(path, f'{rest.rstrip()}\n\n[projects]\nfolder = {toml_text(name)}\nexisting = [{roots}]\n{closed}')
    try:
        return load(path)
    except ConfigError:
        write_private(path, before)
        raise


def public_repositories(path, allowed):
    """Whether Office may send to repositories that anybody can read."""
    before = path.read_text(encoding='utf-8')
    start = re.search(r'(?m)^\[github\][^\n]*\n', before)
    if not start:
        append(path, f'[github]\npublic = {str(allowed).lower()}\n')
        return load(path)
    end = re.compile(r'(?m)^\[').search(before, start.end())
    end = end.start() if end else len(before)
    rest = re.sub(r'(?m)^[ \t]*public[ \t]*=[^\n]*(?:\n|\Z)', '', before[start.end():end])
    write_private(path, f'{before[:start.end()]}public = {str(allowed).lower()}\n{rest}{before[end:]}')
    try:
        return load(path)
    except ConfigError:
        write_private(path, before)
        raise


def choose_folders(path):
    found = list(projects.repositories(Path.home().resolve(), 2))
    print('\nWhat may Office see on this server? The projects you choose will appear disabled in Settings.')
    for number, repository in enumerate(found, 1):
        print(f'{number:>4}  {repository}')
    print('You can also give the path of a folder with several projects: new ones will appear by themselves.')
    for item in input('Numbers or paths, separated by commas: ').split(','):
        item = item.strip()
        if not item:
            continue
        folder = found[int(item) - 1] if item.isdigit() and 0 < int(item) <= len(found) else item
        try:
            print(f'  {folder}: {", ".join(add_folder(path, folder)) or "no repositories yet"}')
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
        name = input('\nTo connect your Claude account, give it a name, for example personal (Enter: not now): ').strip()
        if name:
            config = append(path, f'[[accounts]]\nname = {toml_text(name)}\nprovider = "claude"\n')
            providers.login(config.accounts[0])
        return
    for account in config.accounts:
        if (providers.of(account).SIGN_IN_FROM_OFFICE or not shutil.which(os.path.expanduser(account.program))
                or providers.signed_in(config, account)):
            continue
        if input(f'\nSign in to the "{account.name}" account now? [y/N] ').strip().lower() == 'y':
            providers.login(account)


def unit(path, default):
    chosen = '' if path == default else ' --config "{}"'.format(str(path).replace('%', '%%'))
    program = sys.executable.replace('%', '%%')
    return f'''[Unit]
Description=Dev Office runner
StartLimitIntervalSec=0

[Service]
ExecStart="{program}" -m dch_runner{chosen} run
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
Restart=on-failure
RestartSec=10
TimeoutStopSec=60
MemoryMax=4G
OOMPolicy=continue
TasksMax=1000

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
            raise ConfigError(f'The service could not be created: {error}. Use dch-runner run.') from None
        if result.returncode:
            raise ConfigError(f'The service could not be created ({" ".join(command)}): {result.stderr.strip()[-200:]}')
    print('The runner is working and will start with the server.')


def setup(path, options, default):
    """Everything in one go. Repeating it updates the service and keeps the settings."""
    if not sys.stdin.isatty():
        raise ConfigError('The setup asks questions: run it in a terminal.')
    if not path.exists():
        if not options.office:
            raise ConfigError('--office with the address of your Office is missing.')
        url = check_url(options.office)
        name = options.name or re.sub(r'[^a-zA-Z0-9_-]+', '-', socket.gethostname().split('.')[0]).strip('-_')[:40]
        if not NAME.fullmatch(name):
            raise ConfigError('Choose a name with --name: letters, numbers, hyphens and underscores.')
        create(path, url, name, pair(url, name))
    if not load(path).folders:
        choose_folders(path)
    if not load(path).places:
        folder = input('\nFolder where Office may start new projects, for example ~/projects (Enter: none): ').strip()
        if folder:
            try:
                projects_folder(path, folder)
            except ConfigError as error:
                print(f'  {error}')
    try:
        sign_in(path)
    except (ConfigError, jail.JailError) as error:
        print(f'The account is still pending: {error}')
    install_service(path, default)
