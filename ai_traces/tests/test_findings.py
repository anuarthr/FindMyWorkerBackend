"""What stands out in a trace, from its spans alone. No network and no database."""
from django.test import SimpleTestCase

from ai_traces import attributes as names
from ai_traces.findings import findings
from ai_traces.spans import fail, keep, root, span


class FindingsTests(SimpleTestCase):

    def found(self, steps, about=None):
        """The findings of an answer whose steps write what `steps` does."""
        with keep() as traces, root('agent', 'invoke_agent hiring_agent') as whole:
            steps()
            whole.set_attributes(about or {names.SOURCE: 'model'})
        return findings(traces[0]['spans'])

    def step(self, name, error='', **attributes):
        def write():
            with span(name, {getattr(names, key): value for key, value in attributes.items()}) as opened:
                if error:
                    fail(opened, error)
        return write

    def test_an_answer_that_went_well_has_none(self):
        def steps():
            with span('gateway agent', {names.ROUTE: 'agent'}):
                self.step('chat a', OPERATION='chat')()
            self.step('execute_tool buscar_trabajadores', TOOL='buscar_trabajadores', TOOL_OUTCOME='ok', WORKERS=[1, 2])()
        self.assertEqual(self.found(steps), [])

    def test_a_model_that_failed_and_another_that_answered(self):
        def steps():
            with span('gateway agent', {names.ROUTE: 'agent'}):
                self.step('chat a', 'rate_limited', OPERATION='chat', REQUEST_MODEL='a')()
                self.step('chat b', OPERATION='chat', REQUEST_MODEL='b')()
        self.assertEqual(self.found(steps), [{'code': 'model_failed', 'model': 'a', 'reason': 'rate_limited'}])

    def test_the_last_model_that_failed_is_said_once(self):
        """The gateway ends with the reason of its last attempt: it is the same failure, not another one."""
        def steps():
            with span('gateway agent', {names.ROUTE: 'agent'}) as gateway:
                self.step('chat a', 'timeout', OPERATION='chat', REQUEST_MODEL='a')()
                fail(gateway, 'timeout')
        self.assertEqual(self.found(steps, {names.SOURCE: 'rules', names.REASON: 'timeout'}), [
            {'code': 'model_failed', 'model': 'a', 'reason': 'timeout'}, {'code': 'rules', 'reason': 'timeout'},
        ])

    def test_nobody_could_be_asked(self):
        steps = self.step('gateway agent', 'cooling_down', ROUTE='agent', STATES=['a=minute_limit'])
        self.assertEqual(self.found(steps, {names.SOURCE: 'rules', names.REASON: 'cooling_down'}), [
            {'code': 'nobody_asked', 'reason': 'cooling_down', 'states': ['a=minute_limit']},
            {'code': 'rules', 'reason': 'cooling_down'},
        ])

    def test_a_wait(self):
        whole = {'id': '1', 'parent': '', 'name': 'invoke_agent hiring_agent', 'start_ms': 0, 'duration_ms': 4006.6, 'attributes': {}}
        waited = {'id': '2', 'parent': '1', 'name': 'wait_for_room', 'start_ms': 1.2, 'duration_ms': 2996.4, 'attributes': {}}
        self.assertEqual(findings([whole, waited]), [{'code': 'waited', 'ms': 2996.4}])

    def test_what_the_code_did_with_the_tools(self):
        for steps, expected in (
            (
                self.step('execute_tool proponer_opciones', 'reviews_not_read', TOOL='proponer_opciones', TOOL_OUTCOME='rejected'),
                {'code': 'refused', 'tool': 'proponer_opciones', 'reason': 'reviews_not_read'},
            ),
            (
                self.step('check_message', 'names_unproposed_workers', TOOL_OUTCOME='rejected'),
                {'code': 'refused', 'tool': 'check_message', 'reason': 'names_unproposed_workers'},
            ),
            (
                self.step('execute_tool proponer_opciones', 'second_look', TOOL='proponer_opciones', TOOL_OUTCOME='questioned'),
                {'code': 'second_look', 'tool': 'proponer_opciones'},
            ),
            (
                self.step('execute_tool buscar_trabajadores', TOOL='buscar_trabajadores', TOOL_OUTCOME='ok', WORKERS=[]),
                {'code': 'nothing_found', 'tool': 'buscar_trabajadores'},
            ),
            (
                self.step('retrieval', OPERATION='retrieval', PASSAGES=[]),
                {'code': 'nothing_found', 'tool': 'retrieval'},
            ),
        ):
            with self.subTest(code=expected['code'], tool=expected.get('tool')):
                self.assertEqual(self.found(steps), [expected])

    def test_the_reasons_that_were_replaced_are_of_the_model(self):
        kept = {names.REASONS_KEPT: [True, False, False]}
        nothing = lambda: None  # noqa: E731
        self.assertEqual(self.found(nothing, {names.SOURCE: 'model', **kept}), [{'code': 'reasons_replaced', 'count': 2}])
        self.assertEqual(self.found(nothing, {names.SOURCE: 'rules', names.REASON: 'disabled', **kept}), [
            {'code': 'rules', 'reason': 'disabled'},
        ])

    def test_what_the_messages_of_a_chat_do_not_prove(self):
        about = {names.SOURCE: 'model', names.LEFT_OUT: ['citation_missing', 'value_not_in_messages'], names.LOWERED: 2}
        self.assertEqual(self.found(lambda: None, about), [
            {'code': 'left_out', 'reason': 'citation_missing'}, {'code': 'left_out', 'reason': 'value_not_in_messages'},
            {'code': 'lowered', 'count': 2},
        ])
        self.assertEqual(self.found(lambda: None, {**about, names.LEFT_OUT: [], names.LOWERED: 0}), [])

    def test_a_question_without_a_written_answer(self):
        about = {names.SOURCE: 'search', names.OUTCOME: 'unavailable', names.REASON: 'daily_limit'}
        self.assertEqual(self.found(lambda: None, about), [{'code': 'not_written', 'reason': 'daily_limit'}])

    def test_a_turn_that_did_not_finish(self):
        self.assertEqual(self.found(lambda: None, {names.SOURCE: 'model', names.STOPPED: 'step_limit'}), [
            {'code': 'stopped', 'reason': 'step_limit'},
        ])

    def test_an_exception_says_the_step_it_came_from(self):
        with self.assertRaises(LookupError), keep() as traces, root('agent', 'invoke_agent hiring_agent'):
            self.step('gateway agent', ROUTE='agent')()
            with span('execute_tool buscar_trabajadores', {names.TOOL: 'buscar_trabajadores'}):
                raise LookupError
        self.assertEqual(findings(traces[0]['spans']), [
            {'code': 'broke', 'reason': 'LookupError', 'step': 'execute_tool buscar_trabajadores'},
        ])
