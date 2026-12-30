"""Ask Office for work, one job at a time, and report how it went."""
import fcntl
import shutil
import signal
import time

from . import __version__, claude, projects
from .config import ConfigError, load
from .office import Office, OfficeError

INVENTORY_SECONDS = 60
SIGN_IN_SECONDS = 600


def say(text):
    print(time.strftime('%Y-%m-%d %H:%M:%S ') + text, flush=True)


class Worker:
    def __init__(self, config):
        self.stopping = False
        self.next_inventory = self.next_sign_in = 0
        self.ready = {}
        self.use(config)

    def use(self, config):
        self.config = config
        self.office = Office(config)

    def stop(self, *_):
        self.stopping = True

    def reload(self):
        """Pick up edits without a restart. Keep the last valid file if it breaks."""
        try:
            config = load(self.config.path)
        except ConfigError as error:
            say(f'Configuración sin aplicar: {error}')
            return
        if config != self.config:
            self.use(config)
            self.next_sign_in = 0
            say('Configuración actualizada.')

    def sync(self):
        self.reload()
        if time.monotonic() >= self.next_sign_in:
            self.ready = {item.name: claude.signed_in(self.config, item) for item in self.config.accounts}
            self.next_sign_in = time.monotonic() + SIGN_IN_SECONDS
        found = projects.discover(self.config.folders)
        self.office.post('sync/', {
            'version': __version__,
            'accounts': [{'name': item.name, 'provider': item.provider,
                          'ready': self.ready.get(item.name, False)} for item in self.config.accounts],
            'projects': [{'key': item.key, 'branch': item.branch[:200], 'commit': item.commit,
                          'dirty': item.dirty} for item in found.values()],
        })
        self.next_inventory = time.monotonic() + INVENTORY_SECONDS

    def execute(self, job):
        """Run one job. Office chose names, this host decides what they mean."""
        account = next((item for item in self.config.accounts if item.name == job['account']), None)
        project = projects.discover(self.config.folders).get(job['project'])
        if not account or not project or not project.commit:
            raise claude.AgentError('not_allowed')
        folder = self.config.state_dir / 'jobs' / job['id']
        shutil.rmtree(folder, ignore_errors=True)
        sent = 0
        waiting = []

        def beat(lines):
            nonlocal sent, waiting
            waiting += lines
            if self.stopping:
                raise claude.AgentError('interrupted')
            batch = waiting[:200]
            try:
                reply = self.office.post(f'jobs/{job["id"]}/events/', {
                    'events': [{'seq': sent + index, 'text': text} for index, text in enumerate(batch)]})
            except OfficeError as error:
                if error.status in (400, 401):
                    raise claude.AgentError('interrupted', str(error)) from None
                return False  # A dropped connection keeps the lines for the next beat.
            sent += len(batch)
            waiting = waiting[200:]
            return reply.get('cancel') is True

        try:
            work = folder / 'work'
            try:
                projects.snapshot(project, work)
            except (projects.ProjectError, OSError) as error:
                raise claude.AgentError('snapshot', str(error)) from None
            files, partial = projects.tree(work)
            if beat([f'Copia preparada del commit {project.commit[:8]}: {len(files)} archivos.']):
                raise claude.Cancelled
            with open(folder / 'agent.log', 'w+', encoding='utf-8', errors='replace') as log:
                try:
                    return claude.write_card(self.config, account, work, files, partial, log, beat), project.commit
                finally:
                    log.seek(0)
                    if detail := log.read(4000).strip():
                        say(f'Salida de error del agente: {detail}')
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def work(self, job):
        say(f'Trabajo {job["id"]}: {job["project"]} con {job["account"]}')
        report = {'state': 'done', 'error': '', 'commit': '', 'result': None}
        try:
            report['result'], report['commit'] = self.execute(job)
        except claude.Cancelled:
            report['state'] = 'cancelled'
        except claude.AgentError as error:
            report.update(state='failed', error=error.code)
            say(f'Fallo ({error.code}): {error}')
            if error.code == 'login':
                self.next_sign_in = 0
        self.deliver(job, report)
        self.next_inventory = 0

    def deliver(self, job, report):
        """Keep trying for a while: losing a finished result wastes the account's usage."""
        for attempt in range(8):
            try:
                self.office.post(f'jobs/{job["id"]}/finish/', report)
                say(f'Trabajo {job["id"]}: {report["state"]}')
                return
            except OfficeError as error:
                say(str(error))
                if error.status == 400 and report['state'] == 'done':
                    report = {'state': 'failed', 'error': 'output', 'commit': '', 'result': None}
                    continue
                if error.status in (400, 401, 409) or self.stopping:
                    return
                time.sleep(min(60, 2 ** attempt))

    def step(self):
        """One round. Returns True when there was a job."""
        if time.monotonic() >= self.next_inventory:
            self.sync()
        job = self.office.post('claim/', {}).get('job')
        if not job:
            return False
        self.work({name: str(job[name]) for name in ('id', 'project', 'account')})
        return True


def run(config, once=False):
    config.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(config.state_dir / 'lock', 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ConfigError('Ya hay un runner en marcha con esta configuración.') from None
        shutil.rmtree(config.state_dir / 'jobs', ignore_errors=True)
        worker = Worker(config)
        if once:
            worker.step()
            return
        for name in (signal.SIGTERM, signal.SIGINT):
            signal.signal(name, worker.stop)
        say(f'Runner {config.name} conectado a {config.office_url}')
        delay = config.poll_seconds
        while not worker.stopping:
            try:
                busy = worker.step()
                delay = 0 if busy else worker.config.poll_seconds
            except OfficeError as error:
                say(str(error))
                delay = min(300, max(5, delay * 2))
            until = time.monotonic() + delay
            while not worker.stopping and time.monotonic() < until:
                time.sleep(0.5)
        say('Runner detenido.')
