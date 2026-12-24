"""What is saved of a trace, for how long, and what happens when it cannot be (PostgreSQL)."""
from datetime import timedelta
from io import StringIO
from types import SimpleNamespace
from unittest import mock

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from opentelemetry.trace import SpanKind

from ai_traces import attributes as names
from ai_traces import recorder
from ai_traces.models import RETENTION, Trace
from ai_traces.spans import root, span, tracer


def answer(calls=1):
    """An answer that asked a model `calls` times. Returns what the person gets."""
    with root('intake', 'invoke_workflow problem_intake') as whole:
        for _ in range(calls):
            with span('chat a', {names.OPERATION: 'chat', names.INPUT_TOKENS: 900, names.OUTPUT_TOKENS: 60}):
                pass
        whole.set_attributes({names.SOURCE: 'model', names.OUTCOME: 'request'})
    return 'la respuesta'


class RecorderTests(TestCase):

    def setUp(self):
        # The count of the day is of the process, and other tests write traces too.
        patcher = mock.patch.object(recorder.RECORDER, '_saved', 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_one_row_for_each_answer(self):
        before = timezone.now()
        answer(calls=2)
        trace = Trace.objects.get()
        self.assertEqual((trace.feature, trace.source, trace.outcome, trace.reason), ('intake', 'model', 'request', ''))
        self.assertEqual((trace.model_calls, trace.input_tokens, trace.output_tokens), (2, 1_800, 120))
        self.assertTrue(before <= trace.started_at <= timezone.now())
        self.assertEqual([step['name'] for step in trace.spans], ['invoke_workflow problem_intake', 'chat a', 'chat a'])

    @override_settings(AI_TRACES=False)
    def test_switched_off(self):
        with self.assertNumQueries(0):
            answer()

    def test_a_trace_that_cannot_be_saved_does_not_touch_the_answer(self):
        # Without a duration, the database refuses the row.
        with mock.patch.object(recorder, '_ms', return_value=None), self.assertLogs(recorder.logger, 'ERROR'):
            self.assertEqual(answer(), 'la respuesta')
        # And the transaction it was in goes on.
        self.assertFalse(Trace.objects.exists())

    def test_what_another_library_opens_is_not_ours(self):
        with tracer().start_as_current_span('GET /api/'):
            with span('chat a', {names.OPERATION: 'chat'}):
                pass
        self.assertFalse(Trace.objects.exists())
        self.assertEqual(recorder.RECORDER._open, {})

    @mock.patch.object(recorder, 'MAX_SPANS', 3)
    def test_a_trace_has_a_maximum_of_steps_and_always_its_root(self):
        answer(calls=5)
        self.assertEqual([step['name'] for step in Trace.objects.get().spans], ['invoke_workflow problem_intake'] + ['chat a'] * 3)

    @mock.patch.object(recorder, 'MAX_PER_DAY', 2)
    def test_a_day_has_a_maximum_of_traces(self):
        with self.assertLogs(recorder.logger, 'WARNING') as logs:
            for _ in range(5):
                self.assertEqual(answer(), 'la respuesta')
        self.assertEqual((Trace.objects.count(), len(logs.output)), (2, 1))
        with mock.patch.object(recorder.django_timezone, 'localdate', return_value=timezone.localdate() + timedelta(days=1)):
            answer()
        self.assertEqual(Trace.objects.count(), 3)

    def test_the_old_ones_are_deleted(self):
        for _ in range(3):
            answer()
        old, recent, _new = Trace.objects.all()
        Trace.objects.filter(pk=old.pk).update(started_at=timezone.now() - RETENTION - timedelta(minutes=1))
        Trace.objects.filter(pk=recent.pk).update(started_at=timezone.now() - RETENTION + timedelta(minutes=1))
        out = StringIO()
        call_command('purge_ai_traces', stdout=out)
        self.assertIn('Old traces deleted: 1', out.getvalue())
        self.assertFalse(Trace.objects.filter(pk=old.pk).exists())
        self.assertEqual(Trace.objects.count(), 2)


class AloneTests(TransactionTestCase):
    """As in the app, where nobody has a transaction open."""

    def test_the_person_waits_for_one_trip_to_the_database(self):
        with self.assertNumQueries(1):
            answer()
        self.assertEqual(Trace.objects.count(), 1)


class RowTests(SimpleTestCase):

    def test_the_answer_goes_first_also_if_the_clock_was_put_back(self):
        """And the rest in the order they started: the one that holds others, before them."""
        def closed(number, start, end):
            context = SimpleNamespace(trace_id=1, span_id=number)
            parent = None if number == 1 else SimpleNamespace(span_id=1)
            return SimpleNamespace(
                context=context, parent=parent, name=f'paso {number}', kind=SpanKind.INTERNAL,
                start_time=start * 1_000_000, end_time=end * 1_000_000, attributes={},
            )

        found = recorder.row([closed(4, 90, 95), closed(3, 90, 99), closed(2, 40, 60), closed(1, 100, 110)])
        self.assertEqual(
            [(step['name'], step['start_ms']) for step in found['spans']],
            [('paso 1', 0), ('paso 2', -60), ('paso 3', -10), ('paso 4', -10)],
        )
