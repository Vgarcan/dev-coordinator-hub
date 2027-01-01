"""Run a provider's device sign-in and pass its link and code to Office.

The person signs in on the provider's own page. The session is written by the
official program on this host. Neither Office nor this module ever sees it.
"""
import threading

from . import jail, providers
from .agent import stop
from .office import OfficeError

MINUTES = 16


def run(config, account, office):
    def tell(state, link='', code=''):
        try:
            office.post('sign-in/', {'account': account.name, 'state': state, 'link': link, 'code': code})
        except OfficeError:
            pass  # Office drops a request that gets no answer.

    module = providers.of(account)
    try:
        account.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        process = module.device_login(config, account)
    except (jail.JailError, OSError):
        tell('failed')
        return
    timer = threading.Timer(MINUTES * 60, stop, [process])
    timer.daemon = True
    timer.start()
    seen, told = '', False
    try:
        for line in process.stdout:
            seen = (seen + line)[-4000:]
            if not told and (found := module.device_code(seen)):
                tell('waiting', *found)
                told = True
        process.wait()
    finally:
        timer.cancel()
        process.stdout.close()
    tell('done' if process.returncode == 0 and providers.signed_in(config, account) else 'failed')
