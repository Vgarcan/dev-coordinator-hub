"""The official programs this runner knows how to drive."""
from . import claude, codex, jail
from .config import PROVIDERS

MODULES = {'claude': claude, 'codex': codex}
assert set(MODULES) == set(PROVIDERS)


def of(account):
    return MODULES[account.provider]


def signed_in(config, account):
    if not account.home.is_dir():
        return False
    try:
        return of(account).signed_in(config, account)
    except jail.JailError:
        return False


def login(account):
    account.home.mkdir(parents=True, exist_ok=True, mode=0o700)
    return of(account).login(account)


def describe(config):
    """List each program with its version and models. An empty version means it is missing."""
    found = []
    folder = config.state_dir / 'probe'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, module in MODULES.items():
        program = config.program(name)
        version, models = '', []
        try:
            words = jail.ask(config, program, ['--version'], folder, module.environment()).stdout.split()
            version = next((word for word in words if word[:1].isdigit()), '')[:40]
            models = module.models(config, program, folder)[:40] if version else []
        except jail.JailError:
            pass
        found.append({'name': name, 'version': version, 'models': models,
                      'sign_in': module.SIGN_IN_FROM_OFFICE})
    return found
