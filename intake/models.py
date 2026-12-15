import uuid

from django.conf import settings
from django.db import models


class IntakeLog(models.Model):
    """
    One row per call to POST /api/intake/: who answered, how long it took and
    what it decided. Never the text: descriptions can carry personal data.
    """

    class Source(models.TextChoices):
        MODEL = 'model', 'Model'
        CACHE = 'cache', 'Cached model answer'
        RULES = 'rules', 'Keyword rules'
        GUARD = 'guard', 'Only orders to the assistant'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='intake_logs',
    )
    source = models.CharField(max_length=10, choices=Source.choices)
    # Why the rules answered: disabled, no_key, daily_limit, cooling_down,
    # rate_limited, timeout, http_error, unreachable, bad_response,
    # invalid_output or not_recorded. Empty when the model answered.
    fallback_reason = models.CharField(max_length=30, blank=True)
    provider = models.CharField(max_length=20, blank=True)
    model = models.CharField(max_length=100, blank=True)
    prompt_version = models.CharField(max_length=20)
    latency_ms = models.FloatField(default=0)
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    input_chars = models.PositiveIntegerField(default=0)
    redactions = models.PositiveIntegerField(default=0, help_text='Personal data removed before sending the text')
    blocked_sentences = models.PositiveIntegerField(
        default=0, help_text='Sentences addressed to the assistant, removed before interpreting the text',
    )
    in_scope = models.BooleanField(default=True)
    profession = models.CharField(max_length=20)
    urgency = models.CharField(max_length=10)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.created_at:%Y-%m-%d %H:%M} {self.source} {self.profession}'
