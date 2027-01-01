"""Everything a working installation needs, in the order it is needed."""
import shutil

from . import github, jail, keys, places, programs, projects, providers


def run(config):
    """Yield (name, problem). An empty problem means it is fine. Office shows the same list."""
    yield 'git', '' if shutil.which('git') else 'not installed'
    try:
        jail.check(config)
        yield 'Sandbox: hides private files', ''
        jail.check_closed(config)
        yield 'Sandbox: commands of agents have no network and no session', ''
    except jail.JailError as error:
        yield 'Sandbox', str(error)
    yield ('Browser for the pictures that agents take' if jail.browser(config) else 'No browser, so agents take no pictures'), ''
    for name in sorted({account.provider for account in config.accounts}):
        program = programs.in_use(config, name)
        if lost := programs.missing(config, name, program) if program else []:
            yield programs.TITLES[name], f'{", ".join(lost)} is missing, and its newer models cannot run commands without it. Run dch-runner update {name}'
    for account in config.accounts:
        try:
            jail.program_path(account.program)
        except jail.JailError as error:
            yield f'Account {account.name}', str(error)
            continue
        ready = providers.signed_in(config, account)
        yield f'Account {account.name}', '' if ready else f'run dch-runner login {account.name}'
    try:
        found = github.state(config)
        if found:
            yield f'GitHub: {len(found["repos"])} repositories', found['problem'] or ('' if config.places else 'choose the folder for projects with dch-runner projects FOLDER')
    except github.GitHubError:
        yield 'GitHub: it does not answer now', ''
    if keys.allowed(config):
        try:
            keys.public(config)
            yield 'Keys of projects: ' + ('only this server can open them' if keys.stamp(config) else 'to use them, run dch-runner keys once'), ''
        except (keys.KeyProblem, OSError) as error:
            yield 'Keys of projects', str(error)
    for folder in config.folders:
        count = len(list(projects.repositories(folder.path, folder.depth)))
        if config.places and config.places.folder == folder:
            count += len(places.links(config))
            if not count:
                yield f'Folder {folder.name}: ready for new projects', ''
                continue
        yield (f'Folder {folder.name}: {count} repositories', '') if count else (
            f'Folder {folder.name}', 'has no git repositories')
    if not config.folders:
        yield 'Folders', 'allow one with dch-runner allow FOLDER'
