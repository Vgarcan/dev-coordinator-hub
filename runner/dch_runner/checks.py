"""Everything a working installation needs, in the order it is needed."""
import shutil

from . import jail, projects, providers


def run(config):
    """Yield (name, problem). An empty problem means it is fine. Office shows the same list."""
    yield 'git', '' if shutil.which('git') else 'no está instalado'
    try:
        jail.check(config)
        yield 'Jaula: oculta los archivos privados', ''
    except jail.JailError as error:
        yield 'Jaula', str(error)
    for account in config.accounts:
        try:
            jail.program_path(account.program)
        except jail.JailError as error:
            yield f'Cuenta {account.name}', str(error)
            continue
        ready = providers.signed_in(config, account)
        yield f'Cuenta {account.name}', '' if ready else f'ejecuta dch-runner login {account.name}'
    for folder in config.folders:
        count = len(list(projects.repositories(folder.path, folder.depth)))
        yield (f'Carpeta {folder.name}: {count} repositorios', '') if count else (
            f'Carpeta {folder.name}', 'no contiene repositorios git')
    if not config.folders:
        yield 'Carpetas', 'autoriza alguna con dch-runner allow CARPETA'
