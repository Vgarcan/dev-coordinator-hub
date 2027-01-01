"""Ask Office for work, one job at a time, and report how it went."""
from base64 import b64decode, b64encode
import fcntl
import re
import shutil
import signal
import subprocess
import threading
import time
import traceback

from . import __version__, agent, changes, checks, files, github, history, jail, keys, places, programs, projects, providers, signin, undo
from .agent import AgentError, Cancelled, NoUsage
from .config import PIECES, ConfigError, load
from .office import Office, OfficeError

INVENTORY_SECONDS = 60
REVIEW_SECONDS = 600
LOOK_SECONDS = 86_400  # How often it asks the providers whether there is a newer program.
WATCH_SECONDS = 300  # How often the use of an account with a maximum is looked at while an agent works. The program answers by itself.
MOST_PICTURE = 8_000_000
DISK_LEFT, DISK_USED = 2 * 10**9, 5 * 10**9  # What must stay free on the disk, and the most that one work may write.
LINE = re.compile(r':\d[\d,:-]*$')  # Agents often name a file with its line.


def learned(rows, current):
    """Join what the agent says about each file with the version it read. Unknown files are left out."""
    found = {}
    for row in rows if isinstance(rows, list) else ():
        if isinstance(row, dict) and isinstance(row.get('path'), str) and isinstance(row.get('about'), str):
            path = LINE.sub('', row['path'].strip().removeprefix(jail.WORK + '/').removeprefix('./'))
            if path in current and row['about'].strip():
                found[path] = {'path': path, 'blob': current[path], 'about': agent.plain(row['about'], 240)}
    return list(found.values())[:60]


def still_true(rows, current):
    """Split what Office remembers: files that have not changed, and paths it has to forget."""
    if not current:
        return [], []  # Git gave no list. That does not mean the files changed.
    return ([(path, about) for path, blob, about in rows if current.get(path) == blob],
            [path for path, blob, _ in rows if current.get(path) != blob])


def weight(folder):
    """What a folder takes on the disk, in bytes. One that cannot be measured in time counts as full."""
    try:
        result = subprocess.run(['du', '-s', '--block-size=1', '--', str(folder)], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        return int(result.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return DISK_USED + 1


def say(text):
    print(time.strftime('%Y-%m-%d %H:%M:%S ') + text, flush=True)


def plan_use(before, after):
    """How far each counter of the plan moved while the agent worked. One that started again in between says nothing."""
    first, found = {row['kind']: row for row in before or ()}, {}
    for row in after or ():
        old = first.get(row['kind'])
        if old and old['resets'] and row['resets'] and abs(row['resets'] - old['resets']) < 600 and row['used'] >= old['used']:
            found[row['kind']] = [old['used'], row['used']]
    return found or None


class Worker:
    def __init__(self, config):
        self.stopping = False
        self.next_inventory = self.next_review = self.next_look = self.next_github = 0
        self.github, self.github_key, self.away, self.trips = None, None, threading.Lock(), []
        self.trying = threading.Lock()
        self.soon = False  # Somebody is looking at files now, so the next round comes sooner.
        self.latest = {}
        self.ready = {}
        self.usage, self.unmetered = {}, set()
        self.providers, self.checks, self.web_accounts = [], [], []
        self.signing_in = {}
        self.offered, self.seal, self.sealed = [], '', None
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
            say(f'Configuration not applied: {error}')
            return
        if config != self.file:
            self.use(config)
            self.next_review = 0
            say('Configuration updated.')

    def measure(self, account):
        """Read how much of the plan is used. It costs nothing."""
        if account.name in self.unmetered:
            return
        try:
            windows = providers.of(account).usage(self.config, account)
        except NoUsage:
            self.unmetered.add(account.name)
            self.usage.pop(account.name, None)
            return
        except jail.JailError:
            windows = None
        self.usage[account.name] = {'windows': windows, 'at': int(time.time())}

    def within_limits(self, job):
        """Look again right before spending. Not knowing is not permission."""
        account = next((item for item in self.config.accounts if item.name == job.account), None)
        if not account:
            return True
        self.measure(account)
        windows = self.usage.get(account.name, {}).get('windows')
        if not job.max_used:
            return True
        if windows is None:
            return False
        used = {window['kind']: window['used'] for window in windows}
        return all(used.get(kind, 0) < top for kind, top in job.max_used.items())

    def reached(self, job):
        """Look again while it works. Here not knowing stops nothing, because what it did is already paid for."""
        if not job.max_used or self.within_limits(job):
            return ''
        windows = self.usage.get(job.account, {}).get('windows') or ()
        return next((f'{job.account} has used {row["used"]}% of {"the 5 hours" if row["kind"] == "session" else "the week"}.'
                     for row in windows if row['used'] >= job.max_used.get(row['kind'], 101)), '')

    def look(self):
        """Ask each provider which version is the newest. It installs nothing."""
        self.next_look = time.monotonic() + LOOK_SECONDS
        for name in providers.MODULES:
            if programs.in_use(self.config, name):
                try:
                    self.latest[name] = programs.latest(name)
                except programs.UpdateError as error:
                    say(str(error))
                    self.next_look = time.monotonic() + 3600

    def ask_github(self):
        """Which repositories the key shows. What was known stays when GitHub does not answer."""
        try:
            stamp = self.config.github.key_file.stat().st_mtime_ns
        except OSError:
            stamp = None
        if stamp == self.github_key and time.monotonic() < self.next_github:
            return
        self.next_github = time.monotonic() + REVIEW_SECONDS
        try:
            self.github, self.github_key = github.state(self.config), stamp
        except github.GitHubError as error:
            say(str(error))

    def sync(self):
        self.reload()
        self.ask_github()
        review = time.monotonic() >= self.next_review
        # Accounts without a session are cheap to ask about, and someone may be waiting for them.
        self.ready = {item.name: (self.ready.get(item.name) and not review)
                      or providers.signed_in(self.config, item) for item in self.config.accounts}
        if review:
            if time.monotonic() >= self.next_look:
                self.look()
            self.providers = [{**row, **programs.state(self.config, row['name'], self.latest.get(row['name'], ''))}
                              for row in providers.describe(self.config)]
            self.checks = [{'name': agent.plain(name, 120), 'problem': agent.plain(problem)}
                           for name, problem in checks.run(self.file)]
            self.offered = list(places.existing(self.config))
            self.next_review = time.monotonic() + REVIEW_SECONDS
        if review or keys.stamp(self.config) != self.sealed:
            self.sealed = keys.stamp(self.config)
            try:
                self.seal = keys.seal(self.config)
            except (keys.KeyProblem, OSError) as error:
                self.seal = ''
                say(f'Keys of projects: {error}')
        for item in self.config.accounts:
            # An account that has just signed in shows its figures at once.
            if self.ready[item.name] and (review or item.name not in self.usage):
                self.measure(item)
        found, changeable = places.discover(self.config), places.changeable(self.config)
        in_file = {item.name for item in self.file.accounts}
        reply = self.office.post('sync/', {
            'version': __version__,
            'max_minutes': self.config.timeout_minutes,
            'providers': self.providers,
            'checks': self.checks,
            'github': {'repos': [{'name': name, 'private': row['private']} for name, row in self.github['repos'].items()],
                       'ends': self.github['ends'], 'problem': self.github['problem'][:300]} if self.github and self.config.places else None,
            'places': {'folder': self.config.places.folder.name, 'existing': self.offered} if self.config.places else None,
            'accounts': [{'name': item.name, 'provider': item.provider, 'in_file': item.name in in_file,
                          'ready': self.ready[item.name],
                          **({'usage': self.usage[item.name]} if item.name in self.usage else {})}
                         for item in self.config.accounts],
            'projects': [{'key': item.key, 'branch': item.branch[:200], 'commit': item.commit,
                          'dirty': item.dirty, 'changeable': item.key in changeable, 'held': self.kept(item.key)} for item in found.values()],
            'seal': self.seal,
        })
        self.next_inventory = time.monotonic() + INVENTORY_SECONDS
        self.tell_history(found, reply.get('history'))
        rows = reply.get('accounts', [])
        if rows != self.web_accounts:
            self.web_accounts = rows
            self.use(self.file)
            self.next_inventory = 0

    def kept(self, key):
        try:
            return keys.held(self.config, key)
        except keys.KeyProblem:
            return {}

    def tell_history(self, found, wanted):
        """Send branches and changes of the projects Office asks for, when they are not the ones it has."""
        for key, known in wanted.items() if isinstance(wanted, dict) else ():
            project = found.get(key)
            if project and project.commit and (current := history.mark(project)) != known:
                try:
                    self.office.post('history/', {'project': key, 'mark': current, 'history': history.read(project)})
                except OfficeError as error:
                    say(f'History of {key}: {error}')  # The next round tries again.

    def attend(self, reply):
        """Do what Office asks beside any job: a new project, a link to an old one or a sign-in."""
        if isinstance(order := reply.get('send'), dict):
            self.outside(self.send, order)
        if isinstance(order := reply.get('folder'), dict) and order.get('kind') == 'github':
            self.outside(self.bring, order)
        elif isinstance(order, dict):
            say(f'Project requested from Office: {agent.plain(order.get("name"), 60)}')
            problem = places.arrange(self.config, order)
            self.fresh(order, problem)
            if problem:
                try:
                    self.office.post('folders/', {'id': order.get('id'), 'error': problem})
                except OfficeError as error:
                    say(str(error))  # Office says by itself that there was no answer.
            self.offered = list(places.existing(self.config))
            self.next_inventory = 0  # The next round shows it, and that tells Office that it is done.
        if isinstance(order := reply.get('back'), dict) and order.get('name') in providers.MODULES:
            self.go_back(order['name'], str(order.get('to')))
        if isinstance(order := reply.get('undo'), dict):
            self.undo(order)
        if isinstance(order := reply.get('join'), dict):
            self.join(order)
        if isinstance(order := reply.get('key'), dict):
            self.key(order)
        if isinstance(order := reply.get('check'), dict):
            self.outside(self.check, order, self.trying)
        self.soon = reply.get('soon') is True
        if isinstance(order := reply.get('read'), dict):
            self.read(order)
        name = reply.get('sign_in')
        account = next((item for item in self.config.accounts if item.name == name), None)
        busy = self.signing_in.get(name)
        if not account or not providers.of(account).SIGN_IN_FROM_OFFICE or (busy and busy.is_alive()):
            return

        def work():
            say(f'Sign-in of {name} requested from Office')
            signin.run(self.config, account, self.office)
            self.next_inventory = 0

        self.signing_in[name] = threading.Thread(target=work, daemon=True)
        self.signing_in[name].start()

    def fresh(self, order, problem):
        """A project that starts now does not find the keys of an older one with its name."""
        if not problem and self.config.places:
            try:
                keys.drop(self.config, f'{self.config.places.folder.name}/{order.get("name")}')
            except (keys.KeyProblem, OSError) as error:
                say(f'Keys of projects: {error}')

    def outside(self, work, order, turn=None):
        """GitHub may take minutes. It goes on beside everything else, one thing at a time. So does a check with real keys."""
        def run():
            with turn or self.away:
                work(order)
            self.next_inventory = 0
        self.trips = [*(trip for trip in self.trips if trip.is_alive()), threading.Thread(target=run, daemon=True)]
        self.trips[-1].start()

    def bring(self, order):
        """Copy a repository of GitHub into the projects folder. When it works, the project appears by itself."""
        say(f'Bringing {agent.plain(order.get("source"), 150)} from GitHub, requested from Office')
        try:
            problem = github.attend_bring(self.config, (self.github or {}).get('repos', {}), order)
            self.fresh(order, problem)
        except Exception as error:  # Nobody foresaw it, and the owner is waiting.
            traceback.print_exc()
            problem = f'The runner could not go on: {type(error).__name__}. Its own record says more.'
        if problem:
            say(problem)
            self.tell('folders/', {'id': order.get('id'), 'error': problem})

    def send(self, order):
        """Show what would go to GitHub, or send it. Only the projects that this host lets Office change."""
        key, doing = str(order.get('project')), order.get('do') is True
        say(f'{"Sending to GitHub" if doing else "Looking at what would go to GitHub"} from {agent.plain(key, 80)}, requested from Office')
        project = places.changeable(self.config).get(key)
        try:
            answer = (github.attend_send(self.config, project, (self.github or {}).get('repos', {}), order) if project
                      else {'error': 'This server does not let Office send that project.'})
        except Exception as error:
            traceback.print_exc()
            answer = {'error': f'The runner could not go on: {type(error).__name__}. Its own record says more.'}
        if problem := answer.get('error'):
            say(problem)
        self.tell('sends/', {'id': order.get('id'), 'do': doing, **answer})

    def go_back(self, name, version):
        """Office may only name the copy from before, which is already here. An agent at work ends with the one it has."""
        say(f'Going back to {name} {agent.plain(version, 40)}, requested from Office')
        problem = ''
        try:
            programs.back(self.config, name, version)
        except (programs.UpdateError, OSError) as error:
            problem = agent.plain(error, 200)
            say(problem)
        try:
            self.office.post('programs/', {'name': name, 'to': version, 'error': problem})
        except OfficeError as error:
            say(str(error))  # The next inventory shows which one is in use.
        self.next_inventory = self.next_review = 0

    def undo(self, order):
        """Show what going back would change, or do it. This host decides which projects may change, not Office."""
        key, doing = str(order.get('project')), order.get('do') is True
        say(f'{"Going back" if doing else "Looking at how to go back"} in {agent.plain(key, 80)}, requested from Office')
        project = places.changeable(self.config).get(key)
        answer = undo.attend(project, order) if project else {'error': 'This server does not let Office change that project.'}
        if problem := answer.get('error'):
            say(problem)
        self.tell('undo/', {'id': order.get('id'), 'do': doing, **answer})

    def join(self, order):
        """Add to the branch in use a change that the owner accepted. Only in the projects that this host lets Office change."""
        key = str(order.get('project'))
        say(f'Joining an accepted change in {agent.plain(key, 80)}')
        project = places.changeable(self.config).get(key)
        answer = changes.attend(project, order) if project else {'error': 'This server does not let Office change that project.'}
        if problem := answer.get('error'):
            say(problem)
        self.tell('joins/', {'id': order.get('id'), **answer})

    def read(self, order):
        """Show the owner the files of a project: the same ones that an agent would get, without passwords."""
        project = places.discover(self.config).get(str(order.get('project')))
        answer = files.attend(project, order) if project else {'error': 'This server does not offer that project any more.'}
        try:
            self.office.post('files/', {'id': order.get('id'), **answer})
        except OfficeError as error:
            say(f'Files of {agent.plain(order.get("project"), 80)}: {error}')  # Office says by itself that there was no answer.

    def key(self, order):
        """Keep or forget a real key of a project. Only its name is ever written down."""
        say(f'{"Forgetting" if order.get("forget") is True else "Keeping"} the key {agent.plain(order.get("name"), 64)} of {agent.plain(order.get("project"), 80)}, requested from Office')
        answer = keys.attend(self.config, order)
        if problem := answer.get('error'):
            say(problem)
        self.tell('keys/', {'id': order.get('id'), 'mark': order.get('mark'), **answer})

    def check(self, order):
        """Run the check of the owner with the real keys, on a change that they have read. No agent takes part or sees how it went."""
        number = order.get('id')
        if type(number) is not int or number < 1:
            return say('Office asked for something this runner does not accept.')  # It names a folder, so nothing is done before looking at it.
        say(f'Checking {agent.plain(order.get("project"), 80)} with its real keys, requested from Office')
        folder = self.config.state_dir / 'checks' / str(number)
        try:
            answer = self.checked(order, folder)
        except (keys.KeyProblem, changes.UndoError, projects.ProjectError, jail.JailError, AgentError) as error:
            answer = {'error': agent.plain(error, 300)}
        except Exception as error:  # Nothing of it is printed: what went wrong could carry a key.
            answer = {'error': f'The runner could not go on: {type(error).__name__}.'}
        finally:
            changes.wipe(folder)
        say(answer.get('error') or ('It passed' if answer['ok'] else 'It did not pass'))
        self.tell('checks/', {'id': order.get('id'), **answer})

    def checked(self, order, folder):
        project = places.changeable(self.config).get(str(order.get('project'))) if keys.allowed(self.config) else None
        if not project:
            raise keys.KeyProblem('This server does not check that project with real keys.')
        words, branch, commit = order.get('command'), order.get('branch'), order.get('commit')
        if not isinstance(words, str) or not 0 < len(words) <= 200 or not words.isprintable() or not isinstance(branch, str) or not isinstance(commit, str):
            raise keys.KeyProblem('Office asked for something this runner does not accept.')
        given = agent.read_given(order.get('given') or {})
        keys.approve(self.config, project.key, branch, commit, words, given, order.get('proof'))
        if branch:
            project = changes.starting(project, branch, commit)
        elif commit != project.commit:
            raise keys.KeyProblem('The project has changed since you looked. Load the page again.')
        folder.mkdir(parents=True, mode=0o700)
        return changes.check(self.config, project, words, folder, given)

    def tell(self, path, answer):
        """Say how something went in a project. The history shows it, even if the answer was lost."""
        for attempt in range(4):
            try:
                self.office.post(path, answer)
                break
            except OfficeError as error:
                say(str(error))
                if self.stopping or error.status and error.status < 500:  # A busy Office may take it in a moment.
                    break
                time.sleep(2 ** attempt)
        self.next_inventory = 0

    def fetch(self, job, folder):
        """Bring the pictures of the thread. This host names the files, and only a JPEG of a sensible size is taken."""
        folder.mkdir(mode=0o700)
        found = []
        for number, (key, _) in enumerate(job.pictures, 1):
            for attempt in range(3):
                try:
                    data = b64decode(str(self.office.post(f'jobs/{job.id}/pictures/{key}/', {}).get('data')), validate=True)
                    break
                except (OfficeError, ValueError) as error:
                    if attempt == 2 or self.stopping or getattr(error, 'status', None) in (400, 401):
                        raise AgentError('interrupted', f'A picture could not be brought: {error}') from None
                    time.sleep(2 ** attempt)
            if not data.startswith(b'\xff\xd8\xff') or len(data) > MOST_PICTURE:
                raise AgentError('not_allowed', 'Office sent something that is not a picture.')
            path = folder / f'{number}.jpg'
            path.write_bytes(data)
            found.append(path)
        return found

    def execute(self, job, count, report):
        """Run one job. Office chose names, this host decides what they mean."""
        account = next((item for item in self.config.accounts if item.name == job.account), None)
        project = places.discover(self.config).get(job.project)
        if not account or not project or not project.commit:
            raise AgentError('not_allowed')
        if job.works and (job.project not in places.changeable(self.config) or not changes.BRANCH.fullmatch(job.work['branch'])):
            raise AgentError('not_allowed', 'This server does not let Office change that project.')
        folder = self.config.state_dir / 'jobs' / job.id
        changes.wipe(folder)
        sent = 0
        waiting = []

        folder.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        free = shutil.disk_usage(folder.parent).free

        def room():
            """Nothing else limits how much a command may write in the copy."""
            nonlocal free
            now = shutil.disk_usage(folder.parent).free
            if now < DISK_LEFT:
                raise AgentError('disk', 'The disk of the server is almost full.')
            if free - now > DISK_USED:
                if weight(folder) > DISK_USED:
                    raise AgentError('disk', f'It had written more than {DISK_USED // 10**9} GB.')
                free = now  # It was somebody else.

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
            room()
            self.attend(reply)
            sent += len(batch)
            waiting = waiting[200:]
            return reply.get('cancel') is True

        looked = time.monotonic()

        def watched(lines):
            """While the AI works, its account may reach the maximum."""
            nonlocal looked
            if beat(lines):
                return True
            if time.monotonic() - looked >= WATCH_SECONDS:
                if words := self.reached(job):
                    raise AgentError('maximum', words)
                looked = time.monotonic()
            return False

        try:
            work = folder / 'work'
            try:
                start = changes.starting(project, **job.change) if job.change else project
                # The project manager works from what is already known, so it gets an empty folder.
                work.mkdir(parents=True, mode=0o700) if job.kind == 'manage' else projects.snapshot(start, work)
                before = changes.marks(work) if job.works else None
                pending = changes.pending(project, start.commit) if job.change and job.kind != 'manage' else ()
                tools = changes.tools(project, work) if job.works else {}
            except (projects.ProjectError, changes.UndoError, OSError) as error:
                raise AgentError('snapshot', str(error)) from None
            pictures = self.fetch(job, folder / 'pictures') if job.pictures and job.kind != 'manage' else []
            files, partial = projects.tree(work)
            current = projects.blobs(start)
            known, stale = still_true(job.known, current)
            if start != project:  # What is remembered is about the branch in use, and this copy has more than that.
                stale = still_true(job.known, projects.blobs(project))[1]
            report.update(commit=start.commit, stale=stale)
            ready = 'Reads your request.' if job.kind == 'manage' else f'Copy ready of commit {start.commit[:8]}: {len(files)} files.'
            if beat([ready, *([f'{len(known)} files are already known and have not changed.'] if known else [])]):
                raise Cancelled
            with open(folder / 'agent.log', 'w+', encoding='utf-8', errors='replace') as log:
                try:
                    result = agent.run(providers.of(account), self.config, account, job, work, files,
                                       partial, log, watched, count, known, pictures, pending, tools)
                except AgentError as error:
                    if job.works and error.code in ('timeout', 'limit', 'budget', 'maximum', 'agent', 'output'):  # What it did until then was already paid for.
                        report['change'] = self.keep(job, project, start, work, before, {}, beat, None)
                    raise
                finally:
                    self.show(job, folder / 'shown')
                    log.seek(0)
                    if detail := log.read(4000).strip():
                        say(f'Error output of the agent: {detail}')
                if lost := next((piece for piece in PIECES[account.provider] if f'{piece}: host executable was not found' in detail), ''):
                    raise AgentError('agent', f'{lost} is missing, so it could not run any command. In the terminal of the server: dch-runner update {account.provider}')
            if job.works:
                report['change'] = self.keep(job, project, start, work, before, result, beat, tools)
                if report['change']:  # It describes its own version of these files, not the one in use.
                    current = {path: blob for path, blob in current.items() if path not in {row['path'] for row in report['change']['files']}}
            result['learned'] = learned(result.get('learned'), current)
            report['result'] = result
        finally:
            changes.wipe(folder)

    def show(self, job, folder):
        """Send the pictures an agent took. Losing one is no reason to lose the work."""
        for name, data in changes.shown(folder) if job.works else ():
            try:
                self.office.post(f'jobs/{job.id}/shown/', {'name': name, 'data': b64encode(data).decode()})
            except OfficeError as error:
                say(f'A picture was not sent: {error}')

    def keep(self, job, project, start, work, before, result, beat, tools):
        """Leave in its own branch what the agent changed, and run the tests on it. ``tools`` is None when it could not finish."""
        try:
            title = agent.plain(result.get('title') or job.prompt.strip().splitlines()[0], 100)
            goes_on = job.change and start.commit != project.commit
            change = changes.keep(project, start.commit, (job.change if goes_on else job.work)['branch'], work, before, changes.message(title, job.work['by'], job.work['number']))
            if not change:
                return None
            change |= {'title': title, 'test': None}
            made, branch = change['commit'], change['branch']
            words = job.work['test'].strip()
            if words and tools is not None:
                if beat([f'Keeps its work in {branch}.', f'Runs the tests: {words}']):
                    raise Cancelled
                change['test'] = test = {'command': words, **changes.test(self.config, project, made, words, work.parent, tools, beat, job.work['given'])}
                # Tests that failed before cannot be blamed on the change, and correcting them was not the request.
                test['before'] = bool(not test['ok'] and start == project
                                      and not changes.test(self.config, project, project.commit, words, work.parent, tools, beat, job.work['given'])['ok'])
            return change
        except (changes.UndoError, projects.ProjectError, jail.JailError, OSError) as error:
            raise AgentError('keep', str(error)) from None

    def work(self, job):
        say(f'Job {job["id"]}: {job["project"]} with {job["account"]}')
        report = {'state': 'done', 'error': '', 'detail': '', 'commit': '', 'result': None, 'tokens': None, 'stale': [], 'plan': None, 'change': None}
        before = None
        try:
            checked = agent.read_job(self.config, job)
            if not self.within_limits(checked):
                say(f'Job {job["id"]} waits: {job["account"]} reached the maximum set in Office')
                self.next_inventory = 0  # The next round tells Office how much is used.
                self.office.post(f'jobs/{job["id"]}/hold/', {})
                return
            before = self.usage.get(checked.account, {}).get('windows')
            self.execute(checked, lambda tokens: report.update(tokens=tokens), report)
        except Cancelled:
            report['state'] = 'cancelled'
        except AgentError as error:
            report.update(state='failed', error=error.code, result=None, detail='' if error.detail == error.code else error.detail)
            say(f'Failure ({error.code}): {error}')
            if error.code == 'login':
                self.next_review = 0
        except Exception as error:  # Nobody foresaw it, and Office must not wait for this work for ever.
            report.update(state='failed', error='agent', result=None, detail=agent.plain(f'The runner could not go on: {type(error).__name__}. Its own record says more.'))
            traceback.print_exc()
        if account := next((item for item in self.config.accounts if item.name == job['account']), None):
            self.measure(account)
            report['plan'] = plan_use(before, self.usage.get(account.name, {}).get('windows'))
        self.deliver(job, report)
        self.next_inventory = 0

    def deliver(self, job, report):
        """Keep trying for a while: losing a finished result wastes the account's usage."""
        for attempt in range(8):
            try:
                self.office.post(f'jobs/{job["id"]}/finish/', report)
                say(f'Job {job["id"]}: {report["state"]}')
                return
            except OfficeError as error:
                say(str(error))
                if error.status == 400 and report['state'] == 'done':
                    report = {**report, 'state': 'failed', 'error': 'output', 'commit': '', 'result': None}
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
            self.next_inventory = self.next_github = 0
        if reply.get('job'):
            self.work(reply['job'])
        return self.next_inventory == 0


def run(config, once=False):
    config.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(config.state_dir / 'lock', 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ConfigError('A runner is already working with this configuration.') from None
        for name in ('jobs', 'checks'):
            changes.wipe(config.state_dir / name)
        keys.sweep(config)
        github.sweep(config)
        worker = Worker(config)
        if once:
            worker.step()
            for trip in worker.trips:
                trip.join()
            return
        for name in (signal.SIGTERM, signal.SIGINT):
            signal.signal(name, worker.stop)
        say(f'Runner {config.name} connected to {config.office_url}')
        delay = config.poll_seconds
        while not worker.stopping:
            try:
                busy = worker.step()
                delay = 0 if busy else 1 if worker.soon else worker.config.poll_seconds
            except OfficeError as error:
                say(str(error))
                delay = min(300, max(5, delay * 2))
            until = time.monotonic() + delay
            while not worker.stopping and time.monotonic() < until:
                time.sleep(0.5)
        say('Runner stopped.')
