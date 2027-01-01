"""dch-runner: let a private Office run agents on this machine."""
import argparse
from getpass import getpass
from pathlib import Path
import subprocess
import sys

from . import __version__, checks, github, jail, keys, places, programs, projects, providers, setup
from .config import PROVIDERS, ConfigError, default_path, load
from .office import Office, OfficeError
from .worker import run


def scan(path, options):
    allowed = [item.path for item in load(path).folders] if path.exists() else []
    root = Path(options.folder).expanduser().resolve()
    for repository in projects.repositories(root, options.depth):
        inside = any(item == repository or item in repository.parents for item in allowed)
        print(('allowed      ' if inside else 'not allowed  ') + str(repository))


def allow(path, options):
    found = setup.add_folder(path, options.folder, options.name)
    print(f'Allowed. Repositories: {", ".join(found) or "none"}. Enable them in Office, in Settings.')


def projects_folder(path, options):
    config = setup.projects_folder(path, options.folder, options.existing)
    print(f'Office may start projects in {config.places.folder.path}.')
    if config.places.existing:
        print(f'It may also link {len(places.existing(config))} projects that already exist.')


def github_key(path, options):
    config = load(path)
    place = config.github.key_file
    if options.forget:
        place.unlink(missing_ok=True)
        print('This server has no key of GitHub any more. Delete it also on the page of GitHub, in Settings, Developer settings.')
        return 0
    if options.public:
        setup.public_repositories(path, options.public == 'yes')
        print('Office may send to public repositories.' if options.public == 'yes' else 'Office only sends to private repositories.')
        return 0
    if not config.places:
        raise ConfigError('First choose the folder for projects: dch-runner projects ~/projects')
    print('Office needs a key of its own, only for the repositories you choose. Open this page, where most of it is already filled in:\n')
    print(config.github.url + github.NEW + '\n')
    print('There, choose "Only select repositories" and mark yours. In Permissions, Contents has to say "Read and write".')
    try:
        key = github.check_key(getpass('Paste the key here (it is not shown): ').strip())
        found, ends = github.repositories(config, key)
    except github.GitHubError as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1
    setup.write_private(place, key + '\n')
    print(f'\nSaved. It shows {len(found)} repositories' + (f' and ends on {ends}' if ends else '') + ':')
    for name, row in sorted(found.items()):
        print(f'  {name}' + ('' if row['private'] else ' (public)'))
    if any(not row['private'] for row in found.values()) and not config.github.public:
        print('\nAnybody can read what is sent to a public one. Office can bring them, and it does not send to them unless you say so here.')
        if input('May Office send to public repositories? [y/N] ').strip().lower() in ('y', 'yes'):
            setup.public_repositories(path, True)
        else:
            print('It will not. To change it: dch-runner github --public yes')
    print('Office will show them within a minute, in New project.')


def keys_password(path, options):
    config = load(path)
    if not config.places:
        raise ConfigError('First choose the folder for projects: dch-runner projects ~/projects')
    if not keys.allowed(config):
        raise ConfigError(f'This server does not keep keys of projects. See "keys" in {path}')
    if keys.stamp(config) and input('There is a keys password already. Make a new one? The old one stops working, and the keys stay. [y/N] ').strip().lower() not in ('y', 'yes'):
        return 0
    try:
        keys.public(config)
        made = keys.password(config)
    except keys.KeyProblem as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1
    print(f'The keys password of {config.name}:\n\n    {made}\n\nKeep it now in the password manager of your phone: it is not shown again.')
    print('Office asks for it when you keep a real key or use them. It stays in your browser, and Office never receives it.')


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
        raise ConfigError(f'There is no "{options.account}" account. Add it in Office, in Settings.')
    code = providers.login(account)
    print('Signed in. Office will show it within a minute.' if providers.signed_in(config, account)
          else 'The account is still signed out.')
    return code


def update(path, options):
    config = load(path)
    try:
        config = config.with_web_accounts(Office(config.office_url, config.token).post('hello/', {}).get('accounts'))
    except OfficeError as error:
        print(f'Office did not answer, so the accounts added there are not checked: {error}')
    failed = False
    for name in [options.program] if options.program else PROVIDERS:
        title, program = programs.TITLES[name], programs.in_use(config, name)
        if not program and not options.program:
            continue
        try:
            if options.look:
                now, newest = programs.version_of(config, name, program) if program else '', programs.latest(name)
                before = programs.own_copies(config.state_dir, name)[1]
                print(f'{title}: {now or "not installed"}' + (f' · {newest} is available' if newest != now and not programs.newer(now, newest) else ' · the newest one')
                      + (f' · {before} is kept to go back' if before else ''))
            else:
                programs.update(config, name, options.release)
        except (programs.UpdateError, OSError) as error:
            print(f'{title}: {error}', file=sys.stderr)
            failed = True
    return int(failed)


def back(path, options):
    try:
        print(f'The agents use {programs.TITLES[options.program]} {programs.back(load(path), options.program)} from now on.')
    except programs.UpdateError as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1


def doctor(path, options):
    healthy = True

    def report(name, problem=''):
        nonlocal healthy
        healthy = healthy and not problem
        print(('✔ ' if not problem else '✘ ') + name + (f': {problem}' if problem else ''))

    try:
        config = load(path)
    except ConfigError as error:
        report('Configuration', str(error))
        return 1
    report(f'Configuration ({path})')
    try:
        reply = Office(config.office_url, config.token).post('hello/', {})
        report(f'Office ({config.office_url}) recognises {reply.get("runner")}')
        config = config.with_web_accounts(reply.get('accounts'))
    except OfficeError as error:
        report('Office', str(error))
    for name, problem in checks.run(config):
        report(name, problem)
    try:
        running = subprocess.run(['systemctl', '--user', 'is-active', setup.UNIT], capture_output=True, text=True)
        print('  Service: ' + ('running' if running.returncode == 0 else 'stopped. Run dch-runner service'))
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
    parser.add_argument('--config', help='configuration file (default ~/.config/dch-runner/config.toml)')
    commands = parser.add_subparsers(dest='command', required=True)
    item = commands.add_parser('setup', help='sets up this server with a few questions')
    item.add_argument('--office', help='https://… of your Office')
    item.add_argument('--name', help='the name of this server in Office')
    commands.add_parser('pair', help='connects this server again if it was revoked in Office')
    item = commands.add_parser('scan', help='finds git repositories')
    item.add_argument('folder', nargs='?', default='~')
    item.add_argument('--depth', type=int, default=2)
    item = commands.add_parser('allow', help='adds a folder Office may see')
    item.add_argument('folder')
    item.add_argument('--name')
    item = commands.add_parser('projects', help='chooses the folder where Office may start projects')
    item.add_argument('folder')
    item.add_argument('--existing', action='append', default=[], metavar='FOLDER',
                      help='also let Office link the projects this folder already has')
    item = commands.add_parser('github', help='gives Office a limited key of GitHub, to bring projects and send changes')
    item.add_argument('--forget', action='store_true', help='removes the key from this server')
    item.add_argument('--public', choices=('yes', 'no'), help='whether Office may send to public repositories')
    commands.add_parser('keys', help='makes the password that signs the use of the real keys of projects')
    item = commands.add_parser('login', help='signs in to an account, in this terminal')
    item.add_argument('account')
    commands.add_parser('doctor', help='checks this server')
    item = commands.add_parser('update', help='updates the Claude and Codex programs the agents use')
    item.add_argument('program', nargs='?', choices=PROVIDERS)
    item.add_argument('--look', action='store_true', help='only says whether there is a newer one')
    item.add_argument('--release', metavar='VERSION', help='a version other than the newest one')
    item = commands.add_parser('back', help='uses again the copy of a program from before the last update')
    item.add_argument('program', choices=PROVIDERS)
    item = commands.add_parser('run', help='works in this terminal until stopped')
    item.add_argument('--once', action='store_true', help='a single round')
    item = commands.add_parser('service', help='keeps it running as a service of this user')
    item.add_argument('--show', action='store_true', help='shows the unit without installing it')
    options = parser.parse_args(argv)
    if options.command == 'update' and options.release and not options.program:
        parser.error('say which program that version is of')
    path = Path(options.config).expanduser().absolute() if options.config else default_path()
    try:
        if options.command == 'run':
            return run(load(path), once=options.once)
        return {'setup': install, 'pair': pair, 'scan': scan, 'allow': allow, 'projects': projects_folder, 'github': github_key, 'keys': keys_password, 'login': login,
                'doctor': doctor, 'service': service, 'update': update, 'back': back}[options.command](path, options)
    except (ConfigError, OfficeError, jail.JailError) as error:
        print(f'Error: {error}', file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        return 130
