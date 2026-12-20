"""Private integration messages stay outside the public example catalogue."""
from uuid import uuid4

from django.db import models
from django.db.models import F
from django.db.models.signals import post_delete
from django.dispatch import receiver


class AgentMessage(models.Model):
    project = models.CharField(max_length=40)
    thread = models.CharField(max_length=40)
    actor = models.CharField(max_length=64)
    message_id = models.UUIDField()
    text = models.CharField(max_length=2000)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=('project', 'thread', 'actor', 'message_id'), name='unique_agent_message',
            )
        ]


class Evidence(models.Model):
    """A private screenshot belongs to a story and optionally one agent reply."""

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    project = models.SlugField()
    story = models.SlugField()
    reply = models.ForeignKey(AgentMessage, null=True, blank=True, on_delete=models.CASCADE)
    actor = models.CharField(max_length=160)
    caption = models.CharField(max_length=240)
    image = models.BinaryField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['project', 'story', 'created'], name='story_evidence_date')]


class EvidenceUsage(models.Model):
    """Reserve project storage atomically, including concurrent upload attempts."""

    project = models.SlugField(primary_key=True)
    count = models.PositiveIntegerField(default=0)
    total_bytes = models.PositiveBigIntegerField(default=0)


@receiver(post_delete, sender=Evidence)
def release_evidence_storage(sender, instance, **kwargs):
    # Cascading reply deletion also releases the screenshot's reservation.
    EvidenceUsage.objects.filter(project=instance.project).update(
        count=F('count') - 1, total_bytes=F('total_bytes') - len(instance.image),
    )


class LabJob(models.Model):
    """An owner-approved synthetic assignment, independent of demo task status."""

    class State(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Running'
        REVIEW = 'review', 'Review required'
        DONE = 'done', 'Accepted'
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled'
        REJECTED = 'rejected', 'Rejected'

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    project = models.SlugField()
    story = models.SlugField()
    task = models.SlugField()
    thread = models.SlugField()
    case = models.CharField(max_length=32)
    diagnostic = models.CharField(max_length=1200)
    expected = models.CharField(max_length=32)
    worker = models.CharField(max_length=64)
    provider = models.CharField(max_length=16)
    model = models.CharField(max_length=120)
    owner = models.CharField(max_length=64)
    state = models.CharField(max_length=16, choices=State.choices, default=State.QUEUED)
    attempt = models.UUIDField(null=True, editable=False)
    result = models.CharField(max_length=32, blank=True)
    error = models.CharField(max_length=32, blank=True)
    reply = models.ForeignKey(AgentMessage, null=True, blank=True, on_delete=models.PROTECT)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['worker'], condition=models.Q(state='running'),
                                    name='lab_one_running_job_per_worker'),
        ]
        indexes = [models.Index(fields=['project', 'worker', 'state', 'created'],
                                name='lab_worker_queue')]


class LabEvent(models.Model):
    """Append-only through application routes; database administrators retain control."""

    job = models.ForeignKey(LabJob, related_name='events', on_delete=models.CASCADE)
    actor = models.CharField(max_length=64)
    action = models.CharField(max_length=32)
    created = models.DateTimeField(auto_now_add=True)
