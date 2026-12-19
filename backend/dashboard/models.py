"""Private integration messages stay outside the public example catalogue."""
from uuid import uuid4

from django.db import models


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
