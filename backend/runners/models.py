"""Machines that run agents, their accounts and projects, and the work they did."""
from datetime import datetime, timedelta, timezone as zones
from uuid import uuid4

from django.conf import settings
from django.core.cache import cache
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Count, F, Max, Q, Sum
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.functional import cached_property

from .glossary import FIXES
from .roles import CHOICES as ROLES

ONLINE = timedelta(seconds=90)
CODE_LIFETIME = timedelta(minutes=15)  # A provider's device code stops working after this.
OLDEST_RUNNER = (0, 2)
RELAYS_SINCE = (0, 4)
MANAGER_SINCE = (0, 5)
THREADS_SINCE = (0, 16)
WORKS_SINCE = (0, 17)
GITHUB_SINCE = (0, 18)
FILES_SINCE = (0, 19)
KEYS_SINCE = (0, 20)
HISTORY_SINCE = '0.6.0'
HIRES = QUESTIONS = 3  # The most of each after a message of the owner.
FRESH = timedelta(minutes=5)  # How long to trust a reading of the plan that says no, or says nothing.
PERCENT = [MinValueValidator(1), MaxValueValidator(100)]
WINDOWS = {'session': '5 hours', 'week': 'Week'}


class Provider(models.TextChoices):
    CLAUDE = 'claude', 'Claude'
    CODEX = 'codex', 'ChatGPT (Codex)'


class Effort(models.TextChoices):
    LOW = 'low', 'Low'
    MEDIUM = 'medium', 'Medium'
    HIGH = 'high', 'High'
    XHIGH = 'xhigh', 'Very high'
    MAX = 'max', 'Maximum'


class Runner(models.Model):
    """One Linux user on one machine. Only a digest of its token is stored."""

    name = models.CharField(max_length=40, unique=True)
    token_sha256 = models.CharField(max_length=64, unique=True, null=True, editable=False)
    version = models.CharField(max_length=20, blank=True)
    paused = models.BooleanField(default=False)
    language = models.CharField(max_length=40, blank=True)
    timeout_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    max_minutes = models.PositiveSmallIntegerField(default=15)
    providers = models.JSONField(default=list, blank=True)
    checks = models.JSONField(default=list, blank=True)
    # The folder where it may start projects, and the names of the ones it could link. Empty when its owner chose none.
    places = models.JSONField(null=True, blank=True)
    # The repositories its key of GitHub shows, the day it ends and what is wrong with it. Empty without a key, which never comes here.
    github = models.JSONField(null=True, blank=True)
    seal = models.TextField(blank=True)  # What closes a real key so that only this server can open it. Empty when it keeps none.
    # The program the owner wants to go back to and to which version, or why it could not be.
    back = models.JSONField(null=True, blank=True)
    sync_wanted = models.BooleanField(default=False)
    last_seen = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def online(self):
        return bool(self.token_sha256 and self.last_seen
                    and timezone.now() - self.last_seen < ONLINE)

    def at_least(self, wanted):
        parts = self.version.split('.')[:2]
        return all(part.isdigit() for part in parts) and tuple(map(int, parts)) >= wanted

    @property
    def outdated(self):
        return bool(self.version) and not self.at_least(OLDEST_RUNNER)

    @property
    def programs(self):
        """The official programs its agents use, whether there is a newer one and whether there is one to go back to."""
        def order(version):
            number, _, trial = version.partition('-')
            return [int(part) if part.isdigit() else 0 for part in number.split('.')], not trial
        found = []
        for row in self.providers:
            latest, before, asked = row.get('latest', ''), row.get('previous', ''), self.back if self.back and self.back['name'] == row['name'] else {}
            if row.get('version'):
                found.append({**row, 'title': Provider(row['name']).label if row['name'] in Provider.values else row['name'],
                              'newer': latest if latest and latest != before and order(latest) > order(row['version']) else '',
                              'later': bool(before) and order(before) > order(row['version']),
                              'going': bool(asked) and not asked.get('problem'), 'problem': asked.get('problem', '')})
        return found

    @property
    def relays(self):
        """Whether its program knows how to share a request between agents."""
        return self.at_least(RELAYS_SINCE)

    @property
    def manages(self):
        """Whether its program knows the project manager and the departments."""
        return self.at_least(MANAGER_SINCE)

    @property
    def talks(self):
        """Whether its agents can go on with a thread that was answered, and receive pictures."""
        return self.at_least(THREADS_SINCE)

    @property
    def can_work(self):
        """Whether its program knows how to keep what agents change, test it and join it."""
        return self.at_least(WORKS_SINCE)

    @property
    def knows_keys(self):
        """Whether its program gives the variables of a project to its commands."""
        return self.at_least(KEYS_SINCE)

    @property
    def knows_github(self):
        """Whether its program can bring projects of GitHub and send there."""
        return self.at_least(GITHUB_SINCE)

    @property
    def knows_files(self):
        """Whether its program can show the files of a project."""
        return self.at_least(FILES_SINCE)

    @property
    def repositories(self):
        return self.github['repos'] if self.github else []

    @property
    def minutes(self):
        """How long each job may last."""
        return self.timeout_minutes or self.max_minutes

    @property
    def problems(self):
        return [check for check in self.checks if check['problem']]

    def provider(self, name):
        return next((item for item in self.providers if item['name'] == name), {})


class Account(models.Model):
    """A provider account on one runner. Its session never leaves that machine."""

    class SignIn(models.TextChoices):
        NONE = '', 'Not requested'
        REQUESTED = 'requested', 'Requested'
        STARTED = 'started', 'Started'
        WAITING = 'waiting', 'Waiting for the code'
        FAILED = 'failed', 'Not completed'

    runner = models.ForeignKey(Runner, related_name='accounts', on_delete=models.CASCADE)
    name = models.CharField(max_length=40)
    provider = models.CharField(max_length=20, choices=Provider.choices)
    model = models.CharField(max_length=80, blank=True)
    in_file = models.BooleanField(default=False)  # Written in the machine's own file.
    ready = models.BooleanField(default=False)
    # What the provider's program says is used, and how much of it the owner allows. Empty means no maximum.
    usage = models.JSONField(null=True, blank=True)
    usage_at = models.DateTimeField(null=True, blank=True)
    max_session = models.PositiveSmallIntegerField(null=True, blank=True, validators=PERCENT)
    max_week = models.PositiveSmallIntegerField(null=True, blank=True, validators=PERCENT)
    price = models.PositiveIntegerField(null=True, blank=True)  # What the owner pays each month, in US dollars. Only to compare.
    sign_in = models.CharField(max_length=10, choices=SignIn.choices, blank=True)
    sign_in_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['runner', 'name'], name='unique_runner_account')]

    def __str__(self):
        return f'{self.name} ({self.get_provider_display()}, {self.runner})'

    @property
    def maker(self):
        """Its provider in one word."""
        return {'claude': 'Claude', 'codex': 'ChatGPT'}[self.provider]

    @property
    def signing_in(self):
        return bool(self.sign_in in ('requested', 'started', 'waiting') and self.sign_in_at
                    and timezone.now() - self.sign_in_at < CODE_LIFETIME)

    @property
    def device_key(self):
        return f'device-sign-in:{self.pk}'

    @property
    def device(self):
        """The provider's link and one-time code. They only live in the cache, for a few minutes."""
        return cache.get(self.device_key) if self.sign_in == self.SignIn.WAITING else None

    @property
    def program(self):
        """What the runner said about this provider's official program."""
        return self.runner.provider(self.provider)

    @property
    def max_used(self):
        return {kind: top for kind, top in (('session', self.max_session), ('week', self.max_week)) if top}

    @property
    def windows(self):
        """The five hours and the week. One that has already started again counts from zero."""
        found, now = [], timezone.now()
        for row in self.usage or ():
            resets = datetime.fromtimestamp(row['resets'], zones.utc) if row['resets'] else None
            renewed = bool(resets and resets <= now)
            found.append({'kind': row['kind'], 'label': WINDOWS[row['kind']], 'used': 0 if renewed else row['used'],
                          'last': row['used'], 'resets': None if renewed else resets,
                          'when': '' if renewed or not resets else moment(resets), 'top': self.max_used.get(row['kind'])})
        return found

    @property
    def waiting(self):
        """Why its requests have to wait, in the owner's words. Empty when they can start."""
        if not self.max_used:
            return ''
        fresh = bool(self.usage_at and timezone.now() - self.usage_at < FRESH)
        if self.usage is None:
            return f'{self.name} has not said how much is used. It will ask again in a few minutes.' if fresh else ''
        for row in self.windows:
            # Just after the renewal the provider may still answer with the old figure.
            used = row['last'] if fresh else row['used']
            if row['top'] and used >= row['top']:
                span = {'session': 'the 5 hours', 'week': 'the week'}[row['kind']]
                return (f'{self.name} has used {used}% of {span} and your maximum is {row["top"]}%. '
                        + (f'It starts again {row["when"]}.' if row['when'] else 'It will ask again in a few minutes.'))
        return ''


def moment(value):
    """When something happens, short enough for a sentence."""
    value = timezone.localtime(value)
    return date_format(value, r'\a\t H:i' if value - timezone.now() < timedelta(hours=20) else r'\o\n j M \a\t H:i')


class Agent(models.Model):
    """A role the owner defines on top of an account. It belongs to one project, or helps on all of them when it has none."""

    class Post(models.TextChoices):
        MANAGER = 'manager', 'Project manager'
        HEAD = 'head', 'Department'

    class Level(models.TextChoices):
        READS = 'reads', 'Reads'
        WORKS = 'works', 'Works'

    project = models.ForeignKey('Project', null=True, blank=True, related_name='agents', on_delete=models.CASCADE)
    # Only for the people the owner deals with. A department's purpose tells the manager when to call it.
    post = models.CharField(max_length=10, choices=Post.choices, blank=True)
    purpose = models.CharField(max_length=200, blank=True)
    role = models.CharField(max_length=10, choices=ROLES, blank=True)
    name = models.CharField(max_length=40)
    account = models.ForeignKey(Account, related_name='agents', on_delete=models.CASCADE)
    model = models.CharField(max_length=80, blank=True)
    effort = models.CharField(max_length=10, choices=Effort.choices, blank=True)
    instructions = models.TextField(max_length=4000, blank=True)
    level = models.CharField(max_length=5, choices=Level.choices, default=Level.READS)  # See works.py.
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['project', 'name'], name='unique_project_agent'),
            models.UniqueConstraint(fields=['name'], condition=Q(project=None), name='unique_shared_agent'),
            models.UniqueConstraint(fields=['project'], condition=Q(post='manager'), name='one_manager_per_project'),
            models.CheckConstraint(condition=Q(post='') | Q(project__isnull=False), name='posts_belong_to_a_project'),
            models.CheckConstraint(condition=Q(level='reads') | Q(project__isnull=False) & ~Q(post='manager'), name='only_a_projects_own_agents_work')]

    def __str__(self):
        return self.name

    @property
    def key(self):
        return str(self.pk)

    @property
    def effective_model(self):
        return self.model or self.account.model


class Photo(models.Model):
    """The face of an agent. A small picture made by this site, kept here so that the daily copy includes it."""

    agent = models.OneToOneField(Agent, related_name='photo', on_delete=models.CASCADE)
    image = models.BinaryField()
    mark = models.CharField(max_length=12)  # Changes with the picture, so browsers ask for the new one.


class Logo(models.Model):
    """What the owner chose to tell an account apart. It stays here: this project does not ship the logos of the providers."""

    account = models.OneToOneField(Account, related_name='logo', on_delete=models.CASCADE)
    image = models.BinaryField()
    mark = models.CharField(max_length=12)


class Change(models.Model):
    """Who changed which setting, and when."""

    user = models.CharField(max_length=150)
    text = models.CharField(max_length=300)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created', '-pk']


class Project(models.Model):
    """A repository inside the zone the host allows. Paths stay on the host."""

    class Tone(models.TextChoices):
        SOFT = 'soft', 'Soft'
        BELL = 'bell', 'Bell'
        TWO = 'two', 'Two notes'
        LOW = 'low', 'Low'
        BRIGHT = 'bright', 'Bright'
        NONE = 'none', 'No sound'

    runner = models.ForeignKey(Runner, related_name='projects', on_delete=models.CASCADE)
    key = models.CharField(max_length=200)
    branch = models.CharField(max_length=200, blank=True)
    commit = models.CharField(max_length=64, blank=True)
    dirty = models.BooleanField(default=False)
    available = models.BooleanField(default=True)
    enabled = models.BooleanField(default=False)  # Switched on by the owner in Settings.
    changeable = models.BooleanField(default=False)  # Its server says whether this site may ask it to go back. Never decided here.
    card = models.JSONField(null=True, blank=True)
    card_commit = models.CharField(max_length=64, blank=True)
    card_at = models.DateTimeField(null=True, blank=True)
    # What its departments may do without asking.
    budget = models.PositiveIntegerField(default=100_000)
    ask_first = models.BooleanField(default=False)
    test_command = models.CharField(max_length=200, blank=True)  # Its server runs it in a closed zone, on what agents change.
    check_command = models.CharField(max_length=200, blank=True)  # The one that uses the real keys, only when the owner asks.
    held = models.JSONField(default=dict, blank=True)  # The real keys that its server has: each name and the addresses it may go to.
    # What it may spend each week, in Office dollars, and what the owner added for one week only. See budgets.py.
    weekly = models.PositiveIntegerField(null=True, blank=True)
    extra = models.PositiveIntegerField(default=0)
    extra_week = models.DateField(null=True, blank=True)  # The Monday of that week.
    # Whether it may call the owner, and how it sounds while the site is open.
    alerts = models.BooleanField(default=True)
    tone = models.CharField(max_length=6, choices=Tone.choices, default=Tone.SOFT)

    class Meta:
        ordering = ['key']
        constraints = [models.UniqueConstraint(fields=['runner', 'key'], name='unique_runner_project')]

    def __str__(self):
        return self.key

    @property
    def title(self):
        return self.key.rpartition('/')[2]

    @property
    def initials(self):
        words = [word for word in self.title.replace('_', '-').replace('.', '-').split('-') if word]
        return ''.join(word[0] for word in words[:2]).upper() if len(words) > 1 else self.title[:2].upper()

    @property
    def folder(self):
        return self.key.rpartition('/')[0]

    @property
    def usable(self):
        return bool(self.available and self.enabled and self.commit and not self.runner.outdated)


class Device(models.Model):
    """A browser that receives notices. Its address and keys come from the browser, and only serve to send to it."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='devices', on_delete=models.CASCADE)
    name = models.CharField(max_length=60)
    endpoint = models.CharField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=100)
    auth = models.CharField(max_length=40)
    problem = models.CharField(max_length=200, blank=True)
    created = models.DateTimeField(auto_now_add=True)


class Start(models.Model):
    """A project the owner asked a server to start, or to link when it already exists there."""

    class Kind(models.TextChoices):
        NEW = 'new', 'New project'
        LINK = 'link', 'Existing project'
        GITHUB = 'github', 'From GitHub'

    class State(models.TextChoices):
        REQUESTED = 'requested', 'Waiting for the server'
        SENT = 'sent', 'The server is on it'
        DONE = 'done', 'Ready'
        FAILED = 'failed', 'Not done'

    runner = models.ForeignKey(Runner, related_name='starts', on_delete=models.CASCADE)
    kind = models.CharField(max_length=6, choices=Kind.choices)
    name = models.CharField(max_length=40)
    about = models.TextField(blank=True)
    source = models.CharField(max_length=200, blank=True)  # One of the names the server offered.
    state = models.CharField(max_length=9, choices=State.choices, default=State.REQUESTED)
    problem = models.CharField(max_length=300, blank=True)
    project = models.ForeignKey(Project, null=True, blank=True, on_delete=models.SET_NULL)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created', '-pk']

    @property
    def key(self):
        return f'{self.runner.places["folder"]}/{self.name}' if self.runner.places else ''

    @property
    def is_open(self):
        return self.state in (self.State.REQUESTED, self.State.SENT)

    @property
    def silent(self):
        """The server took it and never said how it went."""
        return self.state == self.State.SENT and timezone.now() - self.created > timedelta(minutes=20 if self.kind == self.Kind.GITHUB else 5)


class History(models.Model):
    """The branches and latest changes of a project, as its server last saw them. It is a picture: Git keeps the truth."""

    project = models.OneToOneField(Project, related_name='history', on_delete=models.CASCADE)
    mark = models.CharField(max_length=64)
    data = models.JSONField()
    seen = models.DateTimeField()


class Reading(models.Model):
    """The list of files of a project, when it has no path, or what is inside one of them. Only while the owner reads it: see files.py."""

    class State(models.TextChoices):
        ASKED = 'asked', 'Waiting for the server'
        LOOKING = 'looking', 'Reading'
        DONE = 'done', 'Here'
        FAILED = 'failed', 'Not read'

    project = models.ForeignKey(Project, related_name='readings', on_delete=models.CASCADE)
    path = models.CharField(max_length=600, blank=True)
    state = models.CharField(max_length=7, choices=State.choices, default=State.ASKED)
    known = models.CharField(max_length=64)  # The last change that Office knew when it asked.
    commit = models.CharField(max_length=64, blank=True)  # The one that the server read.
    data = models.JSONField(null=True, blank=True)
    picture = models.BinaryField(null=True, blank=True)
    problem = models.CharField(max_length=300, blank=True)
    moved = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['project', 'path'], name='one_reading_of_each_file')]

    @property
    def waiting(self):
        return self.state in (self.State.ASKED, self.State.LOOKING)


class Variable(models.Model):
    """Something a project reads from its environment. Agents use the test value. The real key only passes through here, closed: see keys.py."""

    project = models.ForeignKey(Project, related_name='variables', on_delete=models.CASCADE)
    name = models.CharField(max_length=64)
    test = models.CharField(max_length=500, blank=True)
    sealed = models.JSONField(null=True, blank=True)  # On its way to the server, which is the only one that can open it.
    proof = models.CharField(max_length=100, blank=True)  # That it was the owner: signed in the browser with a password that never comes here.
    leaving = models.BooleanField(default=False)  # The server still has to forget it.
    mark = models.CharField(max_length=32, blank=True)  # Says which order an answer is about.
    problem = models.CharField(max_length=300, blank=True)
    moved = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['project', 'name'], name='one_variable_of_each_name')]

    @property
    def moving(self):
        return self.leaving or self.sealed is not None


class Trial(models.Model):
    """A check with the real keys that the owner asked for. What it said is for nobody else: see keys.py."""

    class State(models.TextChoices):
        ASKED = 'asked', 'Waiting for the server'
        RUNNING = 'running', 'Checking'
        DONE = 'done', 'Checked'
        FAILED = 'failed', 'Not checked'

    OPEN = (State.ASKED, State.RUNNING)

    project = models.ForeignKey(Project, related_name='trials', on_delete=models.CASCADE)
    branch = models.CharField(max_length=60, blank=True)  # Empty for the project as it is.
    commit = models.CharField(max_length=64)
    title = models.CharField(max_length=150, blank=True)
    command = models.CharField(max_length=200)
    given = models.JSONField(default=dict, blank=True)  # The test values of that moment, which are signed too.
    proof = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=7, choices=State.choices, default=State.ASKED)
    ok = models.BooleanField(default=False)
    said = models.JSONField(null=True, blank=True)  # How it ended, how long it took and where it tried to go.
    problem = models.CharField(max_length=300, blank=True)
    user = models.CharField(max_length=150, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    moved = models.DateTimeField()

    class Meta:
        ordering = ['-created', '-pk']

    @property
    def is_open(self):
        return self.state in self.OPEN


class Undo(models.Model):
    """Going back in a project. Its server looks first, the owner decides, and then the server adds one more change."""

    class Kind(models.TextChoices):
        ONE = 'one', 'Undo one change'
        POINT = 'point', 'Return to a point'

    class State(models.TextChoices):
        ASKED = 'asked', 'Waiting for the server'
        LOOKING = 'looking', 'Looking at what would change'
        SEEN = 'seen', 'Waiting for you'
        AGREED = 'agreed', 'Waiting for the server'
        DOING = 'doing', 'Going back'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Not done'

    project = models.ForeignKey(Project, related_name='undos', on_delete=models.CASCADE)
    kind = models.CharField(max_length=5, choices=Kind.choices)
    commit = models.CharField(max_length=64)
    subject = models.CharField(max_length=200, blank=True)
    user = models.CharField(max_length=150)
    state = models.CharField(max_length=7, choices=State.choices, default=State.ASKED)
    seen = models.JSONField(null=True, blank=True)  # What would change. Forgotten once it is done.
    problem = models.CharField(max_length=300, blank=True)
    made = models.CharField(max_length=64, blank=True)  # The change that went back.
    saved = models.CharField(max_length=200, blank=True)  # The branch with the work that was not in Git.
    created = models.DateTimeField(auto_now_add=True)
    moved = models.DateTimeField()

    class Meta:
        ordering = ['-created', '-pk']

    @property
    def busy(self):
        return self.state in (self.State.ASKED, self.State.LOOKING, self.State.AGREED, self.State.DOING)

    @property
    def key(self):
        return str(self.pk)

    @property
    def title(self):
        return f'{"Undo" if self.kind == self.Kind.ONE else "Return to"}: {self.subject or self.commit[:7]}'

    @property
    def url(self):
        return reverse('runners:undo', args=[self.pk])


class Send(models.Model):
    """Sending a project to GitHub. Its server looks first, the owner decides, and then it sends exactly that."""

    class State(models.TextChoices):
        ASKED = 'asked', 'Waiting for the server'
        LOOKING = 'looking', 'Looking at what would go out'
        SEEN = 'seen', 'Waiting for you'
        AGREED = 'agreed', 'Waiting for the server'
        DOING = 'doing', 'Sending'
        DONE = 'done', 'Sent'
        FAILED = 'failed', 'Not sent'

    project = models.ForeignKey(Project, related_name='sends', on_delete=models.CASCADE)
    repo = models.CharField(max_length=140, blank=True)  # Chosen here only when the project has none yet. Then, the one its server says.
    branch = models.CharField(max_length=200, blank=True)
    user = models.CharField(max_length=150)
    state = models.CharField(max_length=7, choices=State.choices, default=State.ASKED)
    seen = models.JSONField(null=True, blank=True)  # What would go out. Forgotten once it is sent.
    problem = models.CharField(max_length=300, blank=True)
    commit = models.CharField(max_length=64, blank=True)
    count = models.PositiveIntegerField(default=0)
    created = models.DateTimeField(auto_now_add=True)
    moved = models.DateTimeField()

    class Meta:
        ordering = ['-created', '-pk']

    @property
    def busy(self):
        return self.state in (self.State.ASKED, self.State.LOOKING, self.State.AGREED, self.State.DOING)

    @property
    def key(self):
        return str(self.pk)

    @property
    def title(self):
        return f'Send to {self.repo or "GitHub"}'

    @property
    def url(self):
        return reverse('runners:send', args=[self.pk])


class Goal(models.Model):
    """Something the owner wants from a project, and how they will know that it is done."""

    class State(models.TextChoices):
        ACTIVE = 'active', 'In progress'
        PLANNED = 'planned', 'Planned'
        DONE = 'done', 'Done'
        DROPPED = 'dropped', 'Set aside'

    project = models.ForeignKey(Project, related_name='goals', on_delete=models.CASCADE)
    title = models.CharField(max_length=160)
    why = models.TextField(blank=True)
    state = models.CharField(max_length=8, choices=State.choices, default=State.PLANNED)
    position = models.PositiveIntegerField(default=0)
    created = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['position', 'pk']

    def __str__(self):
        return self.title

    @property
    def total(self):
        return len(self.criteria.all())

    @property
    def met(self):
        return sum(bool(item.met) for item in self.criteria.all())

    @property
    def percent(self):
        return 100 * self.met // self.total if self.total else 0

    @property
    def tag(self):
        return {self.State.ACTIVE: 'review', self.State.PLANNED: 'draft', self.State.DONE: 'done', self.State.DROPPED: 'draft'}[self.state]


class Criterion(models.Model):
    """One thing that has to be true. Only the owner says that it is."""

    goal = models.ForeignKey(Goal, related_name='criteria', on_delete=models.CASCADE)
    text = models.CharField(max_length=400)
    met = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['pk']
        verbose_name_plural = 'criteria'


def first_line(text):
    return text.strip().splitlines()[0] if text.strip() else ''


class Relay(models.Model):
    """One thread: what the owner asked, and everything that was said and done about it. ``steps`` keeps who works on it.

    A managed one grows as it goes: the manager passes it on, a department hires and the owner replies (see desk.py).
    Each reply of the owner opens a round, with its own maximum. The other kind has its agents and their order chosen
    beforehand, until the owner replies to it.
    """

    class Hold(models.TextChoices):
        REVIEW = 'review', 'You asked to read each note first.'
        BUDGET = 'budget', 'It reached the most tokens you allowed.'
        UNKNOWN = 'unknown', 'An agent did not say how many tokens it used, so the maximum cannot be checked.'
        PLAN = 'plan', 'It wants to hire help and needs your permission.'
        QUESTION = 'question', 'It needs your answer to go on.'
        CHANGE = 'change', 'A change is ready for you.'

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    project = models.ForeignKey(Project, related_name='relays', on_delete=models.CASCADE)
    goal = models.ForeignKey(Goal, null=True, blank=True, related_name='relays', on_delete=models.SET_NULL)
    prompt = models.TextField()
    steps = models.JSONField()
    max_tokens = models.PositiveIntegerField()
    review = models.BooleanField(default=False)
    managed = models.BooleanField(default=False)
    number = models.PositiveIntegerField(default=0, editable=False)  # Its number in the project, to name it.
    round = models.PositiveSmallIntegerField(default=0)  # Steps that were finished when the owner last replied.
    hold = models.CharField(max_length=10, choices=Hold.choices, blank=True)
    ended = models.BooleanField(default=False)  # The owner decided not to go on.
    requested_by = models.CharField(max_length=150)
    created = models.DateTimeField(auto_now_add=True)
    moved = models.DateTimeField(default=timezone.now, db_index=True)  # The last time anybody said or did something.

    class Meta:
        ordering = ['-created']
        constraints = [models.UniqueConstraint(fields=['project', 'number'], condition=Q(number__gt=0), name='one_number_per_thread')]

    def save(self, *args, **kwargs):
        if self._state.adding and not self.number:
            with transaction.atomic():
                Project.objects.select_for_update().get(pk=self.project_id)
                self.number = (Relay.objects.filter(project=self.project_id).aggregate(most=Max('number'))['most'] or 0) + 1
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)

    @property
    def title(self):
        return first_line(self.prompt)

    @property
    def key(self):
        return str(self.pk)

    @cached_property
    def last(self):
        return self.jobs.order_by('-created').first()

    @property
    def state(self):
        if self.last.is_open:
            return 'running'
        if self.hold == self.Hold.CHANGE:
            return 'waiting'
        if self.last.state == Job.State.DONE and self.last.step == len(self.steps):
            return 'done'
        return 'waiting' if self.hold and not self.ended else 'stopped'

    @property
    def unfinished(self):
        """Whether somebody else is still to work, once the owner says so."""
        return self.state == 'waiting' and self.hold != self.Hold.CHANGE

    @property
    def used(self):
        """Tokens since the owner last wrote, repeated steps too, and how many steps did not report them."""
        total = self.jobs.order_by().filter(step__gt=self.round, started__isnull=False, finished__isnull=False).aggregate(
            tokens=Sum(F('tokens_in') + F('tokens_out'), default=0), silent=Count('pk', filter=Q(tokens_in=None)))
        return total['tokens'], total['silent']

    @property
    def room(self):
        """The most the next step may use before it is stopped halfway. What is left, but enough to be worth starting."""
        return max(self.max_tokens - self.used[0], self.project.budget // 4)

    @property
    def cost(self):
        """Of the whole thread, in Office dollars, or None when no step has a known price."""
        return self.jobs.order_by().aggregate(total=Sum('cost'))['total']

    @property
    def next_step(self):
        """The one that would work now: the following agent, or the same one if it did not finish."""
        return min(self.last.step + (self.last.state == Job.State.DONE), len(self.steps))

    @property
    def next_agent(self):
        return self.steps[self.next_step - 1]['agent']

    @property
    def opening(self):
        """The reply of the owner that they are working on, or None while it is still the first message."""
        key = next((step['entry'] for step in reversed(self.steps[:self.round + 1]) if step.get('entry')), None)
        return self.entries.filter(pk=key).first() if key else None

    @property
    def since(self):
        """What was said after the message they are working on."""
        return self.entries.filter(pk__gt=self.opening.pk) if self.opening else self.entries.all()

    @property
    def question(self):
        return self.entries.filter(kind=Entry.Kind.QUESTION, answer='').first()

    @property
    def plan(self):
        """Who a department wants to hire, while it waits for permission."""
        return [step for step in self.steps[self.last.step:] if step.get('part') == 'worker'] if self.hold == self.Hold.PLAN else []

    @property
    def names(self):
        return ' → '.join(plan['agent'] for plan in self.steps)


class Job(models.Model):
    class Kind(models.TextChoices):
        CARD = 'card', 'Summary'
        ASK = 'ask', 'Request'
        NOTE = 'note', 'Note'
        MANAGE = 'manage', 'Project manager'
        LEAD = 'lead', 'Department'

    class State(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Working'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled'

    class Error(models.TextChoices):
        LOGIN = 'login', 'The account needs to sign in on the server.'
        LIMIT = 'limit', 'The account has reached its usage limit.'
        TIMEOUT = 'timeout', 'The time limit ran out.'
        INTERRUPTED = 'interrupted', 'The runner stopped halfway through the job.'
        NOT_ALLOWED = 'not_allowed', 'The runner does not allow that project or that account.'
        SNAPSHOT = 'snapshot', 'The project copy could not be prepared.'
        SANDBOX = 'sandbox', 'The agent\'s sandbox could not be opened.'
        OUTPUT = 'output', 'The agent\'s answer did not have the expected format.'
        MODEL = 'model', 'The provider does not accept that model.'
        AGENT = 'agent', 'The agent ended with an error.'
        KEEP = 'keep', 'What the agent changed could not be kept.'
        BUDGET = 'budget', 'It used the most tokens you allow for a request.'
        MAXIMUM = 'maximum', 'The account reached your maximum while it worked.'
        DISK = 'disk', 'The disk of the server was filling up.'

    OPEN = (State.QUEUED, State.RUNNING)

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    project = models.ForeignKey(Project, related_name='jobs', on_delete=models.CASCADE)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.CARD)
    relay = models.ForeignKey(Relay, null=True, blank=True, related_name='jobs', on_delete=models.CASCADE)
    step = models.PositiveSmallIntegerField(null=True, blank=True)
    # Copied when the job is created, so later edits do not rewrite history.
    agent = models.CharField(max_length=40, blank=True)
    account = models.CharField(max_length=40)
    model = models.CharField(max_length=80, blank=True)
    effort = models.CharField(max_length=10, choices=Effort.choices, blank=True)
    instructions = models.TextField(blank=True)
    prompt = models.TextField(blank=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.QUEUED)
    error = models.CharField(max_length=12, choices=Error.choices, blank=True)
    detail = models.CharField(max_length=300, blank=True)
    requested_by = models.CharField(max_length=150)
    commit = models.CharField(max_length=64, blank=True)
    # As the provider's program reports them. Empty when it did not, for example in a request that was stopped.
    tokens_in = models.PositiveBigIntegerField(null=True, blank=True)
    tokens_cached = models.PositiveBigIntegerField(null=True, blank=True)
    tokens_out = models.PositiveBigIntegerField(null=True, blank=True)
    used_model = models.CharField(max_length=80, blank=True)
    # In Office dollars at the price of that day. See prices.py. Empty when the model has no known price.
    cost = models.PositiveBigIntegerField(null=True, blank=True)
    # How much of the account's plan was used before and after, for each of its counters.
    plan = models.JSONField(null=True, blank=True)
    result = models.JSONField(null=True, blank=True)
    works = models.BooleanField(default=False)  # It was allowed to change its copy of the project.
    # Whether the owner kept the summary, or found the answer useful.
    accepted = models.BooleanField(null=True)
    cancel_requested = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)
    started = models.DateTimeField(null=True, blank=True)
    finished = models.DateTimeField(null=True, blank=True)
    read = models.DateTimeField(null=True, blank=True)  # When the owner opened what came out of it.

    class Meta:
        ordering = ['-created']
        constraints = [
            models.UniqueConstraint(fields=['relay'], condition=Q(state__in=['queued', 'running']), name='one_open_job_per_thread'),
            models.UniqueConstraint(fields=['project'], condition=Q(state__in=['queued', 'running'], relay=None), name='one_open_summary_per_project')]

    @property
    def is_open(self):
        return self.state in self.OPEN

    @property
    def tokens(self):
        """Read for the first time plus written. What came from the cache costs much less, so it is shown apart."""
        return None if self.tokens_in is None else self.tokens_in + (self.tokens_out or 0)

    @cached_property
    def held(self):
        """Why it stays in the queue when the owner's own limits are the reason, and where to change them."""
        from . import budgets
        if self.state != self.State.QUEUED:
            return None
        if words := budgets.why(self.project):
            return {'words': words, 'fix': 'Add to the budget', 'url': reverse('runners:project', args=[self.project_id]) + '#budget'}
        account = Account.objects.filter(runner=self.project.runner_id, name=self.account).first()
        return {'words': account.waiting, 'fix': 'Change the maximum', 'url': reverse('runners:settings') + '?tab=accounts'} if account and account.waiting else None

    @property
    def waiting(self):
        return self.held['words'] if self.held else ''

    @property
    def to_review(self):
        return self.kind == self.Kind.CARD and self.state == self.State.DONE and self.accepted is None

    @property
    def ran_on(self):
        """The model that did the work, as its program said, or the one that was asked for."""
        return self.used_model or self.model

    @property
    def title(self):
        """The first line of the question, or what the card is about."""
        return self.relay.title if self.relay_id else first_line(self.prompt) or f'Summary of {self.project.title}'

    @property
    def url(self):
        """The page to open from a list. A step is read together with the rest of its relay."""
        # Once the owner has replied, what is new is at the end.
        return reverse('runners:relay', args=[self.relay_id]) + ('#last' if self.relay.round else '') if self.relay_id else reverse('runners:job', args=[self.pk])

    @property
    def place(self):
        return f'Step {self.step} of {len(self.relay.steps)}' if self.relay_id else ''

    @property
    def pause(self):
        """Why its relay waits for the owner after this note."""
        held = self.relay_id and self.state == self.State.DONE and self.relay.hold
        return self.relay.get_hold_display() if held and self.relay.last.pk == self.pk else ''

    @property
    def said(self):
        """What came out of this step, in a few words, for the feed."""
        if self.state != self.State.DONE:
            return self.status.lower()
        if self.kind not in (self.Kind.MANAGE, self.Kind.LEAD):
            return 'note ready' if self.kind == self.Kind.NOTE else self.status.lower()
        result = self.result
        if result['action'] == 'assign':
            return f'passed it to {result["department"]}'
        if result['action'] == 'hire':
            return 'chose who to hire: ' + ' and '.join(row['who'] for row in result['hires'])
        return 'asked you something' if result['action'] == 'ask' else 'answered'

    @property
    def status(self):
        """The state in the owner's words."""
        return 'To review' if self.to_review else 'Waiting for you' if self.pause else {
            self.State.QUEUED: 'Queued', self.State.RUNNING: 'Working', self.State.DONE: 'Done',
            self.State.FAILED: 'Failed', self.State.CANCELLED: 'Stopped'}[self.state]

    @property
    def tag(self):
        """The style of its label in the workspace."""
        return 'waiting_approval' if self.to_review or self.pause else {
            self.State.RUNNING: 'review', self.State.DONE: 'done', self.State.FAILED: 'failed'}.get(self.state, 'draft')

    @property
    def fix(self):
        """Why it failed and what to do, in plain words."""
        return FIXES.get(self.error)

    @property
    def took(self):
        if not self.started or not self.finished:
            return ''
        minutes, seconds = divmod(max(0, round((self.finished - self.started).total_seconds())), 60)
        return f'{minutes} min {seconds} s' if minutes else f'{seconds} s'


class Work(models.Model):
    """What agents changed in a thread. Its server keeps it in a branch of its own until the owner decides. See works.py."""

    class State(models.TextChoices):
        READY = 'ready', 'Waiting for you'
        AGREED = 'agreed', 'Waiting for the server'
        JOINING = 'joining', 'Joining it'
        JOINED = 'joined', 'Accepted'
        DROPPED = 'dropped', 'Discarded'
        FAILED = 'failed', 'Does not fit any more'

    OPEN = (State.READY, State.AGREED, State.JOINING)

    relay = models.ForeignKey(Relay, related_name='works', on_delete=models.CASCADE)
    job = models.ForeignKey(Job, null=True, related_name='+', on_delete=models.SET_NULL)  # The last one that changed it.
    branch = models.CharField(max_length=60)
    base = models.CharField(max_length=64)  # Where it starts from.
    commit = models.CharField(max_length=64)
    title = models.CharField(max_length=150)
    files = models.JSONField()  # What would change. Forgotten once it is decided: Git keeps it.
    more = models.PositiveIntegerField(default=0)
    left = models.PositiveIntegerField(default=0)  # Links that were left out.
    test = models.JSONField(null=True, blank=True)  # How the tests of the project ended. Empty when none were run.
    complete = models.BooleanField(default=True)  # Whether the agent finished.
    state = models.CharField(max_length=7, choices=State.choices, default=State.READY)
    problem = models.CharField(max_length=300, blank=True)
    made = models.CharField(max_length=64, blank=True)  # The change in the branch in use.
    user = models.CharField(max_length=150, blank=True)  # Who decided.
    created = models.DateTimeField(auto_now_add=True)
    moved = models.DateTimeField()

    class Meta:
        ordering = ['-created', '-pk']
        constraints = [models.UniqueConstraint(fields=['relay'], condition=Q(state__in=['ready', 'agreed', 'joining']), name='one_open_change_per_thread')]

    @property
    def busy(self):
        return self.state in (self.State.AGREED, self.State.JOINING)

    @property
    def broken(self):
        return bool(self.test and not self.test['ok'])

    @cached_property
    def checked(self):
        """The last check with the real keys of exactly this version."""
        return Trial.objects.filter(project=self.relay.project_id, branch=self.branch, commit=self.commit).first()

    @property
    def counted(self):
        """How many files and lines, in a few words."""
        number, added, removed = len(self.files) + self.more, *(sum(row[name] for row in self.files) for name in ('added', 'removed'))
        return f'{number} file{"" if number == 1 else "s"}, {added} line{"" if added == 1 else "s"} in, {removed} out'


class Entry(models.Model):
    """What the owner and a department tell each other. Answers and decisions stay in the project's notebook."""

    class Kind(models.TextChoices):
        QUESTION = 'question', 'Question'
        DECISION = 'decision', 'Decision'
        COMMENT = 'comment', 'Comment'

    project = models.ForeignKey(Project, related_name='entries', on_delete=models.CASCADE)
    relay = models.ForeignKey(Relay, null=True, blank=True, related_name='entries', on_delete=models.CASCADE)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    author = models.CharField(max_length=150)
    text = models.TextField()
    options = models.JSONField(default=list, blank=True)
    suggestion = models.TextField(blank=True)
    answer = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)
    answered = models.DateTimeField(null=True, blank=True)
    read = models.DateTimeField(null=True, blank=True)  # When an agent received the comment.

    class Meta:
        ordering = ['-created', '-pk']


class Picture(models.Model):
    """A picture sent in a thread, or taken by an agent. What is kept was made here from the file, without its place or other data."""

    relay = models.ForeignKey(Relay, related_name='pictures', on_delete=models.CASCADE)
    entry = models.ForeignKey(Entry, null=True, blank=True, related_name='pictures', on_delete=models.CASCADE)  # Empty: with the first message.
    job = models.ForeignKey('Job', null=True, blank=True, related_name='pictures', on_delete=models.CASCADE)  # Taken by an agent.
    name = models.CharField(max_length=60, blank=True)
    data = models.BinaryField()
    width = models.PositiveSmallIntegerField()
    height = models.PositiveSmallIntegerField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['pk']

    @property
    def small(self):
        """Its size inside a thread. The page keeps that room before the picture arrives."""
        scale = min(1, 360 / self.width, 280 / self.height)
        return {'width': max(1, round(self.width * scale)), 'height': max(1, round(self.height * scale))}


class FileNote(models.Model):
    """What someone learned about a file, and the version it had. It serves until the file changes."""

    project = models.ForeignKey(Project, related_name='file_notes', on_delete=models.CASCADE)
    path = models.CharField(max_length=400)
    blob = models.CharField(max_length=64)
    about = models.CharField(max_length=240)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated', 'path']
        constraints = [models.UniqueConstraint(fields=['project', 'path'], name='one_note_per_file')]


class JobEvent(models.Model):
    job = models.ForeignKey(Job, related_name='events', on_delete=models.CASCADE)
    seq = models.PositiveIntegerField()
    text = models.CharField(max_length=500)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['seq']
        constraints = [models.UniqueConstraint(fields=['job', 'seq'], name='unique_job_event')]
