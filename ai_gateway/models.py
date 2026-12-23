import uuid

from django.db import models

from .state import COOLING_DOWN, DAILY_LIMIT, OK, PENDING, TOO_LONG


class ModelCall(models.Model):
    """
    One row per call to a model, failed ones included: a request that needed
    two models leaves two rows with the same request_id. One that nobody could
    take leaves a row without a deployment, with attempt 0. Never the text.

    It is the ledger the gateway decides with (state.py), not only a log. The
    columns carry the names of OpenTelemetry's GenAI conventions
    (gen_ai.request.model, gen_ai.usage.input_tokens...), so that they can go
    to a tracing tool as they are.
    """

    class Outcome(models.TextChoices):
        PENDING = PENDING, 'Waiting for the answer'
        OK = OK, 'Answered'
        RATE_LIMITED = 'rate_limited', 'Over the provider\'s quota (429)'
        TIMEOUT = 'timeout', 'Timeout'
        UNREACHABLE = 'unreachable', 'Unreachable'
        HTTP_ERROR = 'http_error', 'HTTP error'
        BAD_RESPONSE = 'bad_response', 'Not a chat completion'
        INVALID_OUTPUT = 'invalid_output', 'An answer the feature cannot use'
        # Nobody was asked (attempt 0).
        DAILY_LIMIT = DAILY_LIMIT, 'Every model had spent its day'
        COOLING_DOWN = COOLING_DOWN, 'Every model was paused'
        TOO_LONG = TOO_LONG, 'The request fits in no model'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request_id = models.UUIDField(db_index=True)
    attempt = models.PositiveSmallIntegerField(default=1)
    started_at = models.DateTimeField()
    route = models.CharField(max_length=30)
    deployment = models.CharField(max_length=120, blank=True)
    provider = models.CharField(max_length=20, blank=True)
    request_model = models.CharField(max_length=100, blank=True)
    response_model = models.CharField(max_length=100, blank=True)
    outcome = models.CharField(max_length=20, choices=Outcome.choices, default=Outcome.PENDING)
    http_status = models.PositiveSmallIntegerField(null=True, blank=True)
    latency_ms = models.FloatField(default=0)
    reserved_tokens = models.PositiveIntegerField(default=0, help_text='Estimated before the call: prompt plus the longest answer')
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    retry_at = models.DateTimeField(null=True, blank=True, help_text='When the provider said it can be asked again')
    remaining_requests = models.PositiveIntegerField(
        null=True, blank=True, help_text='Requests left today by the provider\'s own count',
    )

    class Meta:
        ordering = ['-started_at']
        indexes = [
            models.Index(fields=['deployment', 'started_at'], name='gateway_deployment_time'),
            models.Index(fields=['started_at'], name='gateway_time'),
        ]

    def __str__(self):
        return f'{self.started_at:%Y-%m-%d %H:%M} {self.deployment or self.route} {self.outcome}'
