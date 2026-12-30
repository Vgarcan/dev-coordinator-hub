"""Ask Office for work, one job at a time, and report how it went."""
import fcntl
import shutil
import signal
import threading
import time

from . import __version__, agent, checks, projects, providers, signin
from .agent import AgentError, Cancelled
from .config import ConfigError, load
from .office import Office, OfficeError

INVENTORY_SECONDS = 60
REVIEW_SECONDS = 600


def say(text):
    print(time.strftime('%Y-%m-%d %H:%M:%S ') + text, flush=True)


class Worker:
    def __init__(self, config):
        self.stopping = False
        self.next_inventory = self.next_review = 0
        self.ready = {}
        self.providers, self.checks, self.web_accounts = [], [], []
        self.signing_in = {}
        self.use(config)

    def use(self, config):
        self.file = config
        self.config = config.with_web_accounts(self.web_accounts)
        self.office = Office(config.office_url, config.token)

    def stop(self, *_):
        self.stopping = True

    def reload(self):
        """Pick up edits without a restart. Keep the last valid file if it breaks."""
        try:
            config = load(self.file.path)
        except ConfigError as error:
            say(f'Configuración sin aplicar: {error}')
            return
        if config != self.file:
            self.use(config)
            self.next_review = 0
            say('Configuración actualizada.')

    def sync(self):
        self.reload()
        review = time.monotonic() >= self.next_review
        # Accounts without a session are cheap to ask about, and someone may be waiting for them.
        self.ready = {item.name: (self.ready.get(item.name) and not review)
                      or providers.signed_in(self.config, item) for item in self.config.accounts}
        if review:
            self.providers = providers.describe(self.config)
            self.checks = [{'name': agent.plain(name, 120), 'problem': agent.plain(problem)}
                           for name, problem in checks.run(self.file)]
            self.next_review = time.monotonic() + REVIEW_SECONDS
        found = projects.discover(self.config.folders)
        in_file = {item.name for item in self.file.accounts}
        reply = self.office.post('sync/', {
            'version': __version__,
            'max_minutes': self.config.timeout_minutes,
            'providers': self.providers,
            'checks': self.checks,
            'accounts': [{'name': item.name, 'provider': item.provider, 'in_file': item.name in in_file,
                          'ready': self.ready[item.name]} for item in self.config.accounts],
            'projects': [{'key': item.key, 'branch': item.branch[:200], 'commit': item.commit,
                          'dirty': item.dirty} for item in found.values()],
        })
        self.next_inventory = time.monotonic() + INVENTORY_SECONDS
        rows = reply.get('accounts', [])
        if rows != self.web_accounts:
            self.web_accounts = rows
            self.use(self.file)
            self.next_inventory = 0

    def attend(self, reply):
        """Start a sign-in requested in Office. It runs beside any job."""
        name = reply.get('sign_in')
        account = next((item for item in self.config.accounts if item.name == name), None)
        busy = self.signing_in.get(name)
        if not account or not providers.of(account).SIGN_IN_FROM_OFFICE or (busy and busy.is_alive()):
            return

        def work():
            say(f'Inicio de sesión de {name} pedido desde Office')
            signin.run(self.config, account, self.office)
            self.next_inventory = 0

        self.signing_in[name] = threading.Thread(target=work, daemon=True)
        self.signing_in[name].start()

    def execute(self, job):
        """Run one job. Office chose names, this host decides what they mean."""
        account = next((item for item in self.config.accounts if item.name == job.account), None)
        project = projects.discover(self.config.folders).get(job.project)
        if not account or not project or not project.commit:
            raise AgentError('not_allowed')
        folder = self.config.state_dir / 'jobs' / job.id
        shutil.rmtree(folder, ignore_errors=True)
        sent = 0
        waiting = []

        def beat(lines):
            nonlocal sent, waiting
            waiting += lines
            if self.stopping:
                raise AgentError('interrupted')
            batch = waiting[:200]
            try:
                reply = self.office.post(f'jobs/{job.id}/events/', {
                    'events': [{'seq': sent + index, 'text': text} for index, text in enumerate(batch)]})
            except OfficeError as error:
                if error.status in (400, 401):
                    raise AgentError('interrupted', str(error)) from None
                return False  # A dropped connection keeps the lines for the next beat.
            self.attend(reply)
            sent += len(batch)
            waiting = waiting[200:]
            return reply.get('cancel') is True

        try:
            work = folder / 'work'
            try:
                projects.snapshot(project, work)
            except (projects.ProjectError, OSError) as error:
                raise AgentError('snapshot', str(error)) from None
            files, partial = projects.tree(work)
            if beat([f'Copia preparada del commit {project.commit[:8]}: {len(files)} archivos.']):
                raise Cancelled
            with open(folder / 'agent.log', 'w+', encoding='utf-8', errors='replace') as log:
                try:
                    result = agent.run(providers.of(account), self.config, account, job, work, files,
                                       partial, log, beat)
                    return result, project.commit
                finally:
                    log.seek(0)
                    if detail := log.read(4000).strip():
                        say(f'Salida de error del agente: {detail}')
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def work(self, job):
        say(f'Trabajo {job["id"]}: {job["project"]} con {job["account"]}')
        report = {'state': 'done', 'error': '', 'detail': '', 'commit': '', 'result': None}
        try:
            report['result'], report['commit'] = self.execute(agent.read_job(self.config, job))
        except Cancelled:
            report['state'] = 'cancelled'
        except AgentError as error:
            report.update(state='failed', error=error.code, detail='' if error.detail == error.code else error.detail)
            say(f'Fallo ({error.code}): {error}')
            if error.code == 'login':
                self.next_review = 0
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
                    report = {'state': 'failed', 'error': 'output', 'detail': '', 'commit': '', 'result': None}
                    continue
                if error.status in (400, 401, 409) or self.stopping:
                    return
                time.sleep(min(60, 2 ** attempt))

    def step(self):
        """One round. Returns True when the next one should follow at once."""
        if time.monotonic() >= self.next_inventory:
            self.sync()
        reply = self.office.post('claim/', {})
        self.attend(reply)
        if reply.get('sync') is True:
            self.next_inventory = 0
        if reply.get('job'):
            self.work(reply['job'])
        return self.next_inventory == 0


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
