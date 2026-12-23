import uuid

from django.conf import settings
from django.db import models


class AgentConversation(models.Model):
    """
    A conversation of a client with the hiring agent, between one message and the next.

    What a person writes is kept as the model reads it: without personal data and
    without orders to an assistant (loop.py). It goes with the account, and after a
    month without messages (store.purge, at each boot of the server).
    """

    # It travels in the URL: random, so that nobody can walk through the others. Reading it needs its client anyway.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='agent_conversations',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # Last message. store.py writes it, not auto_now: taking the turn is not a message.
    updated_at = models.DateTimeField(db_index=True)
    # Somebody is answering a message until this moment. Empty: nobody.
    busy_until = models.DateTimeField(null=True, blank=True)
    # What the tools returned: the only thing a proposal can be based on.
    evidence = models.JSONField(default=dict, blank=True)
    # memory.py: up to which message the log goes without results, and up to which as notes.
    cleared = models.PositiveIntegerField(default=0)
    noted = models.PositiveIntegerField(default=0)
    notes = models.TextField(blank=True)

    def __str__(self):
        return f'{self.id}'


class AgentMessage(models.Model):
    """One message of the log, as the model reads it. Only added, never changed: the notes can always be written again."""

    conversation = models.ForeignKey(AgentConversation, on_delete=models.CASCADE, related_name='messages')
    position = models.PositiveIntegerField()  # 1, 2, 3… The instructions are not kept: they are the ones of the code.
    turn = models.PositiveIntegerField()  # each message of the person opens one
    body = models.JSONField()
    created_at = models.DateTimeField()

    class Meta:
        ordering = ['conversation', 'position']
        constraints = [
            # The last net: two answers to the same conversation at once cannot both be saved.
            models.UniqueConstraint(fields=['conversation', 'position'], name='agent_message_position'),
        ]

    def __str__(self):
        return f'{self.conversation_id} {self.position}'
