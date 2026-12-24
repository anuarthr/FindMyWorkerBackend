"""
The steps of an answer, as OpenTelemetry spans.

    with root('intake', 'invoke_workflow problem_intake') as trace:         # one answer
        with span('chat openai/gpt-oss-20b', {...}, kind=CLIENT) as call:   # one step of it
            ...
            call.set_attributes({INPUT_TOKENS: 812})

root() opens a trace and recorder.py saves it when it closes. span() only writes inside one, so
the code uses it always: an evaluation or a command that opens none spends nothing on it.

An exception leaves the name of its class and not its message, which can quote what a person wrote.
"""
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache

from django.conf import settings
from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.trace import SpanKind, StatusCode

from .attributes import AGENT_ROOT, ERROR, FEATURE

logger = logging.getLogger(__name__)

CLIENT = SpanKind.CLIENT  # a call to something outside of this process

kept = ContextVar('ai_traces_kept', default=None)


@contextmanager
def keep():
    """The traces that end inside go to this list and not to the database: for the evaluations and the tests."""
    traces = []
    token = kept.set(traces)
    try:
        yield traces
    finally:
        kept.reset(token)


@contextmanager
def root(feature, name, attributes=None):
    """The trace of one answer. With AI_TRACES off it writes nothing, unless somebody asked to keep() it."""
    if (not settings.AI_TRACES and kept.get() is None) or tracer() is None:
        yield trace.INVALID_SPAN
        return
    # With an empty context, whatever else is open is not above it.
    with _open(name, {FEATURE: feature, AGENT_ROOT: True, **(attributes or {})}, SpanKind.INTERNAL, Context()) as opened:
        yield opened


@contextmanager
def span(name, attributes=None, kind=SpanKind.INTERNAL):
    """A step of the answer under way. Without a trace, a span that writes nothing."""
    if not trace.get_current_span().is_recording():
        yield trace.INVALID_SPAN
        return
    with _open(name, attributes or {}, kind) as opened:
        yield opened


def fail(span, reason):
    """That step did not do its part, and why: a code, never a message."""
    span.set_attribute(ERROR, reason)
    span.set_status(StatusCode.ERROR)


@contextmanager
def _open(name, attributes, kind, context=None):
    with tracer().start_as_current_span(
        name, context=context, kind=kind, attributes=attributes, record_exception=False, set_status_on_exception=False,
    ) as opened:
        try:
            yield opened
        except Exception as error:
            # The step may have said why already, and it knows more than the class.
            if ERROR not in (getattr(opened, 'attributes', None) or ()):
                fail(opened, type(error).__name__)
            raise


@cache
def tracer():
    """
    None if the SDK does not start, for example with a wrong value in one of its OTEL_* variables:
    there are no traces then, and the answers go on.

    The server makes it when it starts (core/asgi.py), so that nobody waits for the SDK to load, and
    the commands that open no trace do without it.

    To send the traces to another tool as well, its exporter would be one more processor here. But
    recorder.py is the one that drops what is not in the list: the exporter would get everything.
    """
    try:
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider

        from .recorder import RECORDER

        provider = TracerProvider(resource=Resource({'service.name': 'findmyworker-backend'}))
        provider.add_span_processor(RECORDER)
        return provider.get_tracer('findmyworker.ai')
    except Exception:
        logger.exception('OpenTelemetry did not start: there are no traces')
        return None
