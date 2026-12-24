from datetime import timedelta

from django.db import models
from django.utils import timezone

RETENTION = timedelta(days=14)


class Trace(models.Model):
    """
    One answer of the AI, step by step, for two weeks. Never a text, nor whose it was.

    The spans are written once and always read together, so they are one JSON and not a table. The
    columns are what the list of the panel filters and shows, worked out from them (recorder.row).
    """

    id = models.CharField(primary_key=True, max_length=32, editable=False)  # OpenTelemetry's, in hexadecimal
    started_at = models.DateTimeField(db_index=True)
    duration_ms = models.FloatField()
    feature = models.CharField(max_length=20)  # intake, agent or knowledge
    source = models.CharField(max_length=10, blank=True)  # who answered: model, cache, rules, guard or search
    outcome = models.CharField(max_length=20, blank=True)  # what came out or, if an exception did, error
    reason = models.CharField(max_length=80, blank=True)  # why the model did not answer, or which exception it was
    model_calls = models.PositiveSmallIntegerField(default=0)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    spans = models.JSONField()

    class Meta:
        ordering = ['-started_at']

    def __str__(self):
        return f'{self.started_at:%Y-%m-%d %H:%M} {self.feature} {self.outcome or self.source}'


def purge(now=None):
    """Deletes the traces older than RETENTION. Returns how many."""
    deleted, _ = Trace.objects.filter(started_at__lt=(now or timezone.now()) - RETENTION).delete()
    return deleted
