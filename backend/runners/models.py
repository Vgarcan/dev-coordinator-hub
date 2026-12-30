"""Machines that run agents, the projects they allow, and the work they did."""
from datetime import timedelta
from uuid import uuid4

from django.db import models
from django.db.models import Q
from django.utils import timezone

ONLINE = timedelta(seconds=90)


class Runner(models.Model):
    """One Linux user on one machine. Only a digest of its token is stored."""

    name = models.CharField(max_length=40, unique=True)
    token_sha256 = models.CharField(max_length=64, unique=True, null=True, editable=False)
    version = models.CharField(max_length=20, blank=True)
    accounts = models.JSONField(default=list, blank=True)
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
    def ready_accounts(self):
        return [account['name'] for account in self.accounts if account['ready']]


class Project(models.Model):
    """A repository the runner's own configuration allows. Paths stay on the host."""

    runner = models.ForeignKey(Runner, related_name='projects', on_delete=models.CASCADE)
    key = models.CharField(max_length=200)
    branch = models.CharField(max_length=200, blank=True)
    commit = models.CharField(max_length=64, blank=True)
    dirty = models.BooleanField(default=False)
    available = models.BooleanField(default=True)
    card = models.JSONField(null=True, blank=True)
    card_commit = models.CharField(max_length=64, blank=True)
    card_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['key']
        constraints = [models.UniqueConstraint(fields=['runner', 'key'], name='unique_runner_project')]

    def __str__(self):
        return self.key


class Job(models.Model):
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
        AGENT = 'agent', 'El agente terminó con un error. El detalle está en el registro del runner.'

    OPEN = (State.QUEUED, State.RUNNING)

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    project = models.ForeignKey(Project, related_name='jobs', on_delete=models.CASCADE)
    account = models.CharField(max_length=40)
    state = models.CharField(max_length=10, choices=State.choices, default=State.QUEUED)
    error = models.CharField(max_length=12, choices=Error.choices, blank=True)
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
