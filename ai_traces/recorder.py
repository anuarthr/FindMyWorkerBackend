"""
Gathers the spans of each trace and saves them as one row when its root closes.

It is a SpanProcessor, the last stop of OpenTelemetry's pipeline. A trace is there to understand
an answer and is not part of it: whatever fails here goes to the log, and the person gets theirs.
"""
import logging
from contextlib import nullcontext
from datetime import datetime, timezone

from django.db import connection, transaction
from django.utils import timezone as django_timezone
from opentelemetry.sdk.trace import SpanProcessor

from .attributes import ERROR, FEATURE, INPUT_TOKENS, OPERATION, OUTCOME, OUTPUT_TOKENS, REASON, SOURCE, known
from .models import Trace
from .spans import kept

logger = logging.getLogger(__name__)

# The longest turn of the agent, with three tools in each of its six calls to the model, leaves 43.
MAX_SPANS = 100
# Of this process: it counts again when it restarts. docs/AI_TRACES.md says how much room they take.
MAX_PER_DAY = 500


class Recorder(SpanProcessor):

    def __init__(self):
        self._open = {}  # trace id -> its closed spans
        self._day, self._saved = None, 0

    def on_start(self, span, parent_context=None):
        # A trace is one of ours: another library's root has no feature.
        if span.parent is None and FEATURE in span.attributes:
            self._open[span.context.trace_id] = []

    def on_end(self, span):
        spans = self._open.get(span.context.trace_id)
        if spans is None:
            return
        if len(spans) < MAX_SPANS or span.parent is None:
            spans.append(span)
        if span.parent is None:
            del self._open[span.context.trace_id]
            try:
                self._save(row(spans))
            except Exception:
                logger.exception('A trace could not be saved')

    def _save(self, values):
        if kept.get() is not None:
            kept.get().append(values)
            return
        today = django_timezone.localdate()
        if self._day != today:
            self._day, self._saved = today, 0
        self._saved += 1
        if self._saved > MAX_PER_DAY:
            if self._saved == MAX_PER_DAY + 1:
                logger.warning('No more traces are saved today: %s already', MAX_PER_DAY)
            return
        # In a savepoint if somebody else's transaction is open, because a failure here must not break it.
        # Otherwise with nothing around: the person waits for each trip to the database.
        with transaction.atomic() if connection.in_atomic_block else nullcontext():
            Trace.objects.create(**values)


RECORDER = Recorder()


def row(spans):
    """The fields of a Trace. The root is the last span to close."""
    *steps, root = spans
    # In the order they started and, at the same instant, the one that holds the other first. The
    # root goes before all of them, also if the clock of the server was put back meanwhile.
    steps.sort(key=lambda span: (span.start_time, -span.end_time))
    steps = [plain(span, root.start_time) for span in (root, *steps)]
    about = known(root.attributes)
    calls = [step['attributes'] for step in steps if step['attributes'].get(OPERATION) == 'chat']
    return {
        'id': f'{root.context.trace_id:032x}',
        'started_at': datetime.fromtimestamp(root.start_time / 1e9, timezone.utc),
        'duration_ms': _ms(root.end_time - root.start_time),
        'feature': about.get(FEATURE, ''),
        'source': about.get(SOURCE, ''),
        'outcome': 'error' if ERROR in about else about.get(OUTCOME, ''),
        'reason': about.get(ERROR) or about.get(REASON, ''),
        'model_calls': len(calls),
        'input_tokens': sum(call.get(INPUT_TOKENS, 0) for call in calls),
        'output_tokens': sum(call.get(OUTPUT_TOKENS, 0) for call in calls),
        'spans': steps,
    }


def plain(span, zero):
    return {
        'id': f'{span.context.span_id:016x}',
        'parent': f'{span.parent.span_id:016x}' if span.parent else '',
        'name': span.name,
        'kind': span.kind.name.lower(),
        'start_ms': _ms(span.start_time - zero),
        'duration_ms': _ms(span.end_time - span.start_time),
        'attributes': known(span.attributes),
    }


def _ms(nanoseconds):
    return round(nanoseconds / 1e6, 1)
