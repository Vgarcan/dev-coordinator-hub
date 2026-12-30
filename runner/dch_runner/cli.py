"""dch-runner: let a private Office run agents on this machine."""
import argparse
from pathlib import Path
import subprocess
import sys

from . import __version__, checks, jail, projects, providers, setup
from .config import ConfigError, default_path, load
from .office import Office, OfficeError
from .worker import run


def scan(path, options):
    allowed = [item.path for item in load(path).folders] if path.exists() else []
    root = Path(options.folder).expanduser().resolve()
    for repository in projects.repositories(root, options.depth):
        inside = any(item == repository or item in repository.parents for item in allowed)
        print(('autorizado   ' if inside else 'sin permiso  ') + str(repository))


def allow(path, options):
    found = setup.add_folder(path, options.folder, options.name)
    print(f'Autorizada. Repositorios: {", ".join(found) or "ninguno"}. Actívalos en Office, en Ajustes.')


def pair(path, options):
    config = load(path)
    setup.write_private(config.token_file, setup.pair(config.office_url, config.name) + '\n')


def login(path, options):
    config = load(path)
    account = next((item for item in config.accounts if item.name == options.account), None)
    if not account:
        rows = Office(config.office_url, config.token).post('hello/', {}).get('accounts')
        account = next((item for item in config.with_web_accounts(rows).accounts
                        if item.name == options.account), None)
    if not account:
        raise ConfigError(f'No hay ninguna cuenta "{options.account}". Añádela en Office, en Ajustes.')
    code = providers.login(account)
    print('Sesión lista. Office lo mostrará en un minuto.' if providers.signed_in(config, account)
          else 'La cuenta sigue sin sesión.')
    return code


def doctor(path, options):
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
    try:
        reply = Office(config.office_url, config.token).post('hello/', {})
        report(f'Office ({config.office_url}) reconoce a {reply.get("runner")}')
        config = config.with_web_accounts(reply.get('accounts'))
    except OfficeError as error:
        report('Office', str(error))
    for name, problem in checks.run(config):
        report(name, problem)
    try:
        running = subprocess.run(['systemctl', '--user', 'is-active', setup.UNIT], capture_output=True, text=True)
        print('  Servicio: ' + ('en marcha' if running.returncode == 0 else 'parado. Ejecuta dch-runner service'))
    except OSError:
        pass
    return 0 if healthy else 1


def service(path, options):
    if options.show:
        print(setup.unit(path, default_path()))
    else:
        load(path)
        setup.install_service(path, default_path())


def install(path, options):
    setup.setup(path, options, default_path())
    print()
    return doctor(path, options)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='dch-runner', description=__doc__)
    parser.add_argument('--version', action='version', version=__version__)
    parser.add_argument('--config', help='archivo de configuración (por defecto ~/.config/dch-runner/config.toml)')
    commands = parser.add_subparsers(dest='command', required=True)
    item = commands.add_parser('setup', help='instala este servidor con unas pocas preguntas')
    item.add_argument('--office', help='https://… de tu Office')
    item.add_argument('--name', help='cómo se llamará este servidor en Office')
    commands.add_parser('pair', help='vuelve a conectar este servidor si se revocó en Office')
    item = commands.add_parser('scan', help='busca repositorios git')
    item.add_argument('folder', nargs='?', default='~')
    item.add_argument('--depth', type=int, default=2)
    item = commands.add_parser('allow', help='amplía la zona que Office puede ver')
    item.add_argument('folder')
    item.add_argument('--name')
    item = commands.add_parser('login', help='inicia sesión en una cuenta, en esta terminal')
    item.add_argument('account')
    commands.add_parser('doctor', help='comprueba este servidor')
    item = commands.add_parser('run', help='trabaja en esta terminal hasta que se detenga')
    item.add_argument('--once', action='store_true', help='una sola ronda')
    item = commands.add_parser('service', help='lo deja en marcha como servicio de este usuario')
    item.add_argument('--show', action='store_true', help='muestra la unidad sin instalarla')
    options = parser.parse_args(argv)
    path = Path(options.config).expanduser().absolute() if options.config else default_path()
    try:
        if options.command == 'run':
            return run(load(path), once=options.once)
        return {'setup': install, 'pair': pair, 'scan': scan, 'allow': allow, 'login': login,
                'doctor': doctor, 'service': service}[options.command](path, options)
    except (ConfigError, OfficeError, jail.JailError) as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        return 130
