"""The steps of an answer: what is written, in what order, and what is not. No network and no database."""
import threading
from unittest import mock

from django.test import SimpleTestCase, override_settings
from opentelemetry.trace import INVALID_SPAN

from ai_traces import attributes as names
from ai_traces.spans import CLIENT, fail, keep, logger, root, span, tracer

SECRET = 'Vivo en la carrera quinta y me llamo Rosalba'


class SpanTests(SimpleTestCase):

    def test_the_steps_of_an_answer(self):
        with keep() as traces, root('intake', 'invoke_workflow problem_intake', {names.SOURCE: 'model'}) as whole:
            with span('gateway intake', {names.ROUTE: 'intake'}):
                with span('chat a', {names.OPERATION: 'chat'}, CLIENT) as call:
                    fail(call, 'timeout')
                with span('chat b', {names.OPERATION: 'chat'}, CLIENT) as call:
                    call.set_attributes({names.INPUT_TOKENS: 900, names.OUTPUT_TOKENS: 60, names.REASONING_TOKENS: None})
            whole.set_attributes({names.OUTCOME: 'request', names.REASON: ''})
        [trace] = traces
        name = {step['id']: step['name'] for step in trace['spans']}
        self.assertEqual([(step['name'], name.get(step['parent']), step['kind']) for step in trace['spans']], [
            ('invoke_workflow problem_intake', None, 'internal'),
            ('gateway intake', 'invoke_workflow problem_intake', 'internal'),
            ('chat a', 'gateway intake', 'client'),
            ('chat b', 'gateway intake', 'client'),
        ])
        first, *_, last = trace['spans']
        self.assertEqual(first['attributes'], {
            names.FEATURE: 'intake', names.AGENT_ROOT: True, names.SOURCE: 'model', names.OUTCOME: 'request',
        })
        # What nobody knows is not written, neither as a zero nor as an empty text.
        self.assertEqual(last['attributes'], {
            names.OPERATION: 'chat', names.INPUT_TOKENS: 900, names.OUTPUT_TOKENS: 60,
        })
        self.assertEqual(trace['spans'][2]['attributes'][names.ERROR], 'timeout')
        self.assertEqual((first['start_ms'], first['duration_ms']), (0, trace['duration_ms']))
        self.assertEqual(
            {key: value for key, value in trace.items() if key not in ('id', 'started_at', 'duration_ms', 'spans')},
            {
                'feature': 'intake', 'source': 'model', 'outcome': 'request', 'reason': '',
                'model_calls': 2, 'input_tokens': 900, 'output_tokens': 60,
            },
        )
        self.assertRegex(trace['id'], r'^[0-9a-f]{32}$')

    def test_without_a_trace_nothing_is_written(self):
        """What an evaluation or a command runs: the same code, with no root above."""
        with keep() as traces, span('chat a', {names.OPERATION: 'chat'}) as call:
            call.set_attributes({names.INPUT_TOKENS: 900})
            fail(call, 'timeout')
        self.assertIs(call, INVALID_SPAN)
        self.assertEqual(traces, [])

    @override_settings(AI_TRACES=False)
    def test_switched_off(self):
        """No row, which this test could not write, and no steps. Who asks to keep them has them all the same."""
        with root('intake', 'invoke_workflow problem_intake') as whole, span('chat a') as call:
            pass
        self.assertEqual((whole, call), (INVALID_SPAN, INVALID_SPAN))
        with keep() as traces, root('intake', 'invoke_workflow problem_intake'), span('chat a'):
            pass
        self.assertEqual(len(traces[0]['spans']), 2)

    def test_without_the_sdk_the_answers_go_on(self):
        """It reads the OTEL_* variables, and one with a wrong value makes it raise. It is said once."""
        tracer.cache_clear()
        self.addCleanup(tracer.cache_clear)
        broken = mock.patch('opentelemetry.sdk.trace.TracerProvider', side_effect=ValueError('OTEL_SPAN_ATTRIBUTE_COUNT_LIMIT'))
        with broken, self.assertLogs(logger, 'ERROR') as logs:
            for _ in range(2):
                with keep() as traces, root('intake', 'invoke_workflow problem_intake') as whole, span('chat a') as call:
                    whole.set_attributes({names.SOURCE: 'model'})
                self.assertEqual((whole, call, traces), (INVALID_SPAN, INVALID_SPAN, []))
        self.assertEqual(len(logs.output), 1)

    def test_an_exception_leaves_its_class_and_not_its_message(self):
        with self.assertRaisesMessage(LookupError, SECRET), keep() as traces:
            with root('agent', 'invoke_agent hiring_agent'), span('execute_tool buscar_trabajadores'):
                raise LookupError(SECRET)
        [trace] = traces
        self.assertEqual((trace['outcome'], trace['reason']), ('error', 'LookupError'))
        self.assertEqual([step['attributes'][names.ERROR] for step in trace['spans']], ['LookupError'] * 2)
        self.assertNotIn('Rosalba', str(trace))

    def test_the_reason_a_step_gave_stays(self):
        """The gateway says why nobody answered and then raises NoAnswer, which says less."""
        with self.assertRaises(LookupError), keep() as traces:
            with root('intake', 'invoke_workflow problem_intake'), span('gateway intake') as step:
                fail(step, 'cooling_down')
                raise LookupError
        whole, step = traces[0]['spans']
        self.assertEqual((step['attributes'][names.ERROR], whole['attributes'][names.ERROR]), ('cooling_down', 'LookupError'))

    def test_two_answers_at_once_do_not_mix(self):
        both, traces = threading.Barrier(2, timeout=10), []

        def answer(feature):
            with keep() as kept:
                with root(feature, f'invoke {feature}'), span(f'chat {feature}'):
                    both.wait()
            traces.extend(kept)

        threads = [threading.Thread(target=answer, args=[feature]) for feature in ('intake', 'agent')]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(
            sorted([step['name'] for step in trace['spans']] for trace in traces),
            [['invoke agent', 'chat agent'], ['invoke intake', 'chat intake']],
        )

    def test_an_answer_is_a_trace_whatever_is_open_around_it(self):
        with keep() as traces, root('agent', 'invoke_agent hiring_agent'), root('intake', 'invoke_workflow problem_intake'):
            pass
        self.assertEqual([(trace['feature'], trace['spans'][0]['parent']) for trace in traces], [('intake', ''), ('agent', '')])


class AttributeTests(SimpleTestCase):

    def test_only_the_names_of_the_list(self):
        self.assertEqual(names.known({'gen_ai.input.messages': 'hola', 'otro': 1, names.INPUT_TOKENS: 3}), {names.INPUT_TOKENS: 3})

    def test_a_text_does_not_fit_in_any_of_them(self):
        """Not even by mistake: each name has its kind of value, and none is a sentence."""
        for name in names.KINDS:
            for value in (SECRET, [SECRET], 'x' * 81, ['x' * 81]):
                with self.subTest(name=name, value=value[:10]):
                    self.assertIn(names.known({name: value}), ({}, {name: []}))

    def test_a_value_of_another_kind_is_left_out(self):
        for name, value in (
            (names.INPUT_TOKENS, 'muchos'), (names.INPUT_TOKENS, True), (names.IN_SCOPE, 1), (names.TRADE, 5),
            (names.WORKERS, 101), (names.WORKERS, 'PLUMBER'),
        ):
            with self.subTest(name=name, value=value):
                self.assertEqual(names.known({name: value}), {})

    def test_a_list_has_a_maximum(self):
        self.assertEqual(names.known({names.WORKERS: tuple(range(50))}), {names.WORKERS: list(range(names.MAX_ITEMS))})
