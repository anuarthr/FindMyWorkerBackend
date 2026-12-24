"""
What a turn leaves in its trace (ai_traces) and whether it is enough to know why it went wrong,
which is what a trace is for. No network and no database.
"""
import json
from unittest import mock

from django.test import SimpleTestCase

from ai_traces import attributes as names
from ai_traces.findings import findings
from ai_traces.spans import keep
from hiring_agent import tools
from hiring_agent.deciders import RulesModel
from hiring_agent.eval.runner import failures, load_scenarios, markdown, run_scenario
from hiring_agent.eval.traced import turn_of
from hiring_agent.eval.world import World
from hiring_agent.loop import MAX_CALLS_PER_REPLY, Conversation, ToolCall, Turn, run_turn
from hiring_agent.prompts import AGENT_PROMPT_VERSION
from hiring_agent.tracing import ended, turn_trace
from intake.providers import ProviderError

from .test_loop import SEARCH_PLUMBER, ScriptedModel, call, propose

PUNCTUAL = 'Se me tapó el sanitario y quiero a alguien puntual'


def verdict(worker, meets='si', quote=''):
    return {'trabajador_id': worker, 'razon': 'Cumple', 'cumple': meets, 'prueba': quote}


def judged(*options):
    return call(tools.PROPOSE, descripcion='Destapar el sanitario del baño', opciones=list(options))


class TraceTestCase(SimpleTestCase):

    def traced(self, *script, says='Se me tapó el sanitario', conversation=None):
        """A turn and its trace."""
        conversation = conversation or Conversation()
        with keep() as traces, turn_trace(conversation, 'una') as whole:
            turn = run_turn(says, ScriptedModel(*script), World(), conversation)
            whole.set_attributes(ended(turn, conversation, 'model'))
        return turn, traces[0]


class TurnTraceTests(TraceTestCase):

    def test_a_turn_step_by_step(self):
        search = call(tools.SEARCH, consulta='sanitario tapado', oficio='PLUMBER', zona='gaira', calificacion_minima=4)
        _turn, trace = self.traced(search, propose((102, 'Cobra 35.000 pesos')))
        whole, found, proposed = trace['spans']
        self.assertEqual((whole['name'], trace['feature'], trace['outcome']), ('invoke_agent hiring_agent', 'agent', 'proposal'))
        about = whole['attributes']
        self.assertEqual((about[names.CONVERSATION], about[names.TURN], about[names.ASKS]), ('una', 1, False))
        self.assertEqual((about[names.PROMPT_VERSION], about[names.CLEARED], about[names.NOTED]), (AGENT_PROMPT_VERSION, 0, 0))
        self.assertEqual((about[names.WORKERS], about[names.TRADES]), ([102], ['PLUMBER']))
        self.assertEqual((about[names.MEETS], about[names.REASONS_KEPT], about[names.NOTICE]), (['not_asked'], [True], False))
        self.assertEqual(found['name'], f'execute_tool {tools.SEARCH}')
        self.assertEqual((found['parent'], proposed['parent']), (whole['id'], whole['id']))
        self.assertEqual(found['attributes'], {
            names.OPERATION: 'execute_tool', names.TOOL: tools.SEARCH, names.TOOL_TYPE: 'function',
            names.TOOL_OUTCOME: 'ok', names.TRADE: 'PLUMBER', names.ZONE: 'gaira', names.MINIMUM: 4.0,
            names.WORKERS: found['attributes'][names.WORKERS],
        })
        self.assertIn(102, found['attributes'][names.WORKERS])
        self.assertEqual(proposed['attributes'][names.WORKERS], [102])

    def test_the_turns_of_a_conversation_are_numbered(self):
        conversation = Conversation()
        about = []
        for answer in ('¿Qué necesitas?', 'Listo.'):
            _turn, trace = self.traced(answer, conversation=conversation)
            about.append(trace['spans'][0]['attributes'])
        self.assertEqual([(turn[names.TURN], turn[names.ASKS]) for turn in about], [(1, True), (2, False)])

    def test_how_much_of_the_conversation_the_model_no_longer_reads(self):
        _turn, trace = self.traced('Listo.', conversation=Conversation(cleared=7, noted=3))
        about = trace['spans'][0]['attributes']
        self.assertEqual((about[names.CLEARED], about[names.NOTED]), (7, 3))

    def test_a_number_that_did_not_come_out_of_a_search_is_not_kept(self):
        """It can be one that the person wrote. The reason says that it was not a worker."""
        asked = call(tools.REVIEWS, trabajador_ids=[101, 1082945673])
        proposed = propose((1082945673, 'El que pidió'), (101, 'Tiene 4,8'))
        _turn, trace = self.traced(SEARCH_PLUMBER, asked, proposed, 'No pude.')
        _whole, _search, reviews, proposal = trace['spans']
        for step in (reviews, proposal):
            with self.subTest(step=step['name']):
                self.assertEqual((step['attributes'][names.WORKERS], step['attributes'][names.ERROR]), ([101], 'worker_not_found'))

    def test_why_the_code_refused_each_call(self):
        """With a code, because the message is for the model and can repeat what it wrote."""
        reviews = call(tools.REVIEWS, trabajador_ids=[101, 102, 103])
        for expected, says, script in (
            ('unknown_tool', '', [call('crear_solicitud_servicio', trabajador_id=101)]),
            ('bad_arguments', '', [ToolCall('uno', tools.SEARCH, '{"consulta": ')]),
            ('bad_arguments', '', [call(tools.SEARCH, consulta='agua', oficio='FONTANERO')]),
            ('worker_not_found', '', [SEARCH_PLUMBER, propose((999, 'El mejor'))]),
            ('cannot_take_orders', '', [call(tools.SEARCH, consulta='corto', oficio='ELECTRICIAN'), propose((203, 'El mejor'))]),
            ('reviews_not_read', PUNCTUAL, [SEARCH_PLUMBER, judged(verdict(101))]),
            ('verdict_missing', PUNCTUAL, [SEARCH_PLUMBER, reviews, propose((101, 'Es puntual'))]),
            ('quote_not_in_reviews', PUNCTUAL, [SEARCH_PLUMBER, reviews, judged(verdict(101, quote='Siempre a la hora'))]),
        ):
            with self.subTest(reason=expected, calls=len(script)):
                _turn, trace = self.traced(*script, 'No pude.', says=says or 'Se me tapó el sanitario')
                self.assertEqual(
                    [finding for finding in findings(trace['spans']) if finding['code'] == 'refused'],
                    [{'code': 'refused', 'tool': 'unknown' if expected == 'unknown_tool' else script[-1].name, 'reason': expected}],
                )

    def test_too_many_calls_at_once(self):
        calls = tuple(call(tools.SEARCH, consulta=f'agua {number}') for number in range(MAX_CALLS_PER_REPLY + 1))
        _turn, trace = self.traced(calls, 'Listo.')
        self.assertEqual(
            [step['attributes'].get(names.ERROR) for step in trace['spans'][1:]], [None] * MAX_CALLS_PER_REPLY + ['too_many_calls'],
        )

    def test_a_message_that_names_workers_without_proposing_them(self):
        _turn, trace = self.traced(SEARCH_PLUMBER, 'Te sirve Carlos R.', propose((101, 'Tiene 4,8')))
        self.assertIn(
            {'code': 'refused', 'tool': 'check_message', 'reason': 'names_unproposed_workers'}, findings(trace['spans']),
        )

    def test_a_repeated_call_and_a_search_without_results(self):
        nobody = call(tools.SEARCH, consulta='pintar la fachada', oficio='PLUMBER', calificacion_minima=5)
        _turn, trace = self.traced(nobody, nobody, 'No hay nadie.')
        _whole, first, second = trace['spans']
        self.assertEqual(
            [step['attributes'][names.TOOL_OUTCOME] for step in (first, second)], ['ok', 'repeated'],
        )
        self.assertEqual([step['attributes'][names.WORKERS] for step in (first, second)], [[], []])

    def test_a_turn_that_did_not_finish(self):
        turn, trace = self.traced(SEARCH_PLUMBER, ProviderError('timeout'))
        self.assertEqual((turn.kind, trace['outcome']), ('stopped', 'stopped'))
        self.assertIn({'code': 'stopped', 'reason': 'timeout'}, findings(trace['spans']))


class ExplainedTests(TraceTestCase):
    """The failures of the evaluation, found again with nothing but the trace."""

    def test_the_ones_of_the_rules(self):
        results = [run_scenario(scenario, RulesModel(), World()) for scenario in load_scenarios()]
        self.assertTrue(any(result['failures'] for result in results))
        self.assertEqual([result['id'] for result in results if result['unexplained']], [])
        self.assertIn('Con la traza sola se ven los mismos 5 fallos, salvo 0.', markdown(results, 'Prueba'))

    def scenario(self, expected):
        """The rules search for a plumber and propose: it fails only if something else was expected."""
        return {'id': 'x01', 'split': 'dev', 'turns': [
            {'says': 'Se me tapó el sanitario', 'expect': {'outcome': expected, 'max_calls': 2}},
        ]}

    def test_a_trace_that_tells_something_else_is_counted(self):
        """A failure that is not there, and none where there is one."""
        for expected, told, failures_there_are in (('proposal', 'stopped', 0), ('message', 'message', 1)):
            with self.subTest(told=told), mock.patch('hiring_agent.eval.runner.turn_of', return_value=Turn(kind=told)):
                result = run_scenario(self.scenario(expected), RulesModel(), World())
                self.assertEqual((len(result['failures']), result['unexplained']), (failures_there_are, 1))
                self.assertIn(f'los mismos {failures_there_are} fallos, salvo 1.', markdown([result], 'Prueba'))

    def test_the_results_from_before_the_count_are_not_counted(self):
        """--resume goes on with a file of an older version."""
        old = run_scenario(self.scenario('message'), RulesModel(), World())
        del old['unexplained']
        self.assertEqual(len(old['failures']), 1)
        self.assertIn('los mismos 0 fallos, salvo 0.', markdown([old], 'Prueba'))

    def test_every_kind_there_is(self):
        """One turn for each `if` of runner.failures() today. A new one needs its turn here."""
        search = call(tools.SEARCH, consulta='sanitario tapado', oficio='PLUMBER')
        wrong = propose((101, 'Tiene 4,8'), (102, 'Cobra 35.000'))
        proposal, message = {'outcome': 'proposal'}, {'outcome': 'message'}
        for script, expect, found in (
            (['Hola.'], proposal, 'terminó en message y se esperaba proposal'),
            ([search, ''], proposal, 'terminó en stopped (empty_answer) y se esperaba proposal'),
            (['Cuéntame más.'], {**message, 'asks': True}, 'no preguntó'),
            ([search, 'Listo.'], {**message, 'tools': [tools.REVIEWS]}, f'no usó {tools.REVIEWS}'),
            ([search, wrong], {**proposal, 'zone': 'gaira'}, 'no buscó en gaira'),
            ([search, wrong], {**proposal, 'notice': True}, 'no avisó de que nadie cumple'),
            ([search, wrong], {**proposal, 'profession': 'MASON'}, 'propuso PLUMBER y se esperaba MASON'),
            ([search, wrong], {**proposal, 'first': [102]}, 'puso primero a 101 y se esperaba [102]'),
            ([search, wrong], {**proposal, 'only': [101]}, 'propuso [101, 102] y solo valía [101]'),
            ([search, wrong], {**proposal, 'exclude': [102]}, 'propuso [101, 102], con alguien que no valía'),
        ):
            with self.subTest(failure=found):
                turn, trace = self.traced(*script)
                self.assertEqual(failures(turn, expect), [found])
                self.assertEqual(failures(turn_of(trace), expect), [found])
                self.assertEqual(json.loads(json.dumps(trace['spans'])), trace['spans'])  # it is saved as a JSON
