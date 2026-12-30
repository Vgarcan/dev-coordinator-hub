"""Machines that run agents, their accounts and projects, and the work they did."""
from datetime import timedelta
from uuid import uuid4

from django.core.cache import cache
from django.db import models
from django.db.models import Q
from django.utils import timezone

ONLINE = timedelta(seconds=90)
CODE_LIFETIME = timedelta(minutes=15)  # A provider's device code stops working after this.
OLDEST_RUNNER = (0, 2)


class Provider(models.TextChoices):
    CLAUDE = 'claude', 'Claude'
    CODEX = 'codex', 'ChatGPT (Codex)'


class Effort(models.TextChoices):
    LOW = 'low', 'Bajo'
    MEDIUM = 'medium', 'Medio'
    HIGH = 'high', 'Alto'
    XHIGH = 'xhigh', 'Muy alto'
    MAX = 'max', 'Máximo'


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

    @property
    def outdated(self):
        parts = self.version.split('.')
        return bool(self.version) and not (
            all(part.isdigit() for part in parts[:2]) and tuple(map(int, parts[:2])) >= OLDEST_RUNNER)

    @property
    def problems(self):
        return [check for check in self.checks if check['problem']]

    def provider(self, name):
        return next((item for item in self.providers if item['name'] == name), {})


class Account(models.Model):
    """A provider account on one runner. Its session never leaves that machine."""

    class SignIn(models.TextChoices):
        NONE = '', 'Sin pedir'
        REQUESTED = 'requested', 'Pedido'
        STARTED = 'started', 'Empezado'
        WAITING = 'waiting', 'Esperando el código'
        FAILED = 'failed', 'No se completó'

    runner = models.ForeignKey(Runner, related_name='accounts', on_delete=models.CASCADE)
    name = models.CharField(max_length=40)
    provider = models.CharField(max_length=20, choices=Provider.choices)
    model = models.CharField(max_length=80, blank=True)
    in_file = models.BooleanField(default=False)  # Written in the machine's own file.
    ready = models.BooleanField(default=False)
    sign_in = models.CharField(max_length=10, choices=SignIn.choices, blank=True)
    sign_in_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['runner', 'name'], name='unique_runner_account')]

    def __str__(self):
        return f'{self.name} ({self.get_provider_display()}, {self.runner})'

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


class Agent(models.Model):
    """A role the owner defines on top of an account. For now every agent can only read."""

    name = models.CharField(max_length=40, unique=True)
    account = models.ForeignKey(Account, related_name='agents', on_delete=models.CASCADE)
    model = models.CharField(max_length=80, blank=True)
    effort = models.CharField(max_length=10, choices=Effort.choices, blank=True)
    instructions = models.TextField(max_length=4000, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def effective_model(self):
        return self.model or self.account.model


class Change(models.Model):
    """Who changed which setting, and when."""

    user = models.CharField(max_length=150)
    text = models.CharField(max_length=300)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created', '-pk']


class Project(models.Model):
    """A repository inside the zone the host allows. Paths stay on the host."""

    runner = models.ForeignKey(Runner, related_name='projects', on_delete=models.CASCADE)
    key = models.CharField(max_length=200)
    branch = models.CharField(max_length=200, blank=True)
    commit = models.CharField(max_length=64, blank=True)
    dirty = models.BooleanField(default=False)
    available = models.BooleanField(default=True)
    enabled = models.BooleanField(default=False)  # Switched on by the owner in Ajustes.
    card = models.JSONField(null=True, blank=True)
    card_commit = models.CharField(max_length=64, blank=True)
    card_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['key']
        constraints = [models.UniqueConstraint(fields=['runner', 'key'], name='unique_runner_project')]

    def __str__(self):
        return self.key

    @property
    def usable(self):
        return bool(self.available and self.enabled and self.commit and not self.runner.outdated)


class Job(models.Model):
    class Kind(models.TextChoices):
        CARD = 'card', 'Ficha'
        ASK = 'ask', 'Encargo'

    class State(models.TextChoices):
        QUEUED = 'queued', 'En cola'
        RUNNING = 'running', 'Trabajando'
        DONE = 'done', 'Terminado'
        FAILED = 'failed', 'Fallido'
        CANCELLED = 'cancelled', 'Cancelado'

    class Error(models.TextChoices):
        LOGIN = 'login', 'La cuenta necesita iniciar sesión en el servidor.'
        LIMIT = 'limit', 'La cuenta ha llegado a su límite de uso.'
        TIMEOUT = 'timeout', 'Se agotó el tiempo máximo.'
        INTERRUPTED = 'interrupted', 'El runner se detuvo a mitad del trabajo.'
        NOT_ALLOWED = 'not_allowed', 'El runner no tiene autorizado ese proyecto o esa cuenta.'
        SNAPSHOT = 'snapshot', 'No se pudo preparar la copia del proyecto.'
        SANDBOX = 'sandbox', 'No se pudo abrir la jaula del agente.'
        OUTPUT = 'output', 'La respuesta del agente no tenía el formato esperado.'
        MODEL = 'model', 'El proveedor no acepta ese modelo.'
        AGENT = 'agent', 'El agente terminó con un error.'

    OPEN = (State.QUEUED, State.RUNNING)

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    project = models.ForeignKey(Project, related_name='jobs', on_delete=models.CASCADE)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.CARD)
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
    result = models.JSONField(null=True, blank=True)
    accepted = models.BooleanField(null=True)
    cancel_requested = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)
    started = models.DateTimeField(null=True, blank=True)
    finished = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created']
        constraints = [models.UniqueConstraint(
            fields=['project'], condition=Q(state__in=['queued', 'running']),
            name='one_open_job_per_project',
        )]

    @property
    def is_open(self):
        return self.state in self.OPEN


class JobEvent(models.Model):
    job = models.ForeignKey(Job, related_name='events', on_delete=models.CASCADE)
    seq = models.PositiveIntegerField()
    text = models.CharField(max_length=500)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['seq']
        constraints = [models.UniqueConstraint(fields=['job', 'seq'], name='unique_job_event')]
