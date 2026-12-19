"""Private integration messages stay outside the public example catalogue."""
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
