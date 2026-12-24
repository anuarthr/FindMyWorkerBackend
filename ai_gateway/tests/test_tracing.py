"""Lo que la pasarela deja en la traza de una respuesta (ai_traces): a quién preguntó y por qué no le sirvió."""
from datetime import timedelta
from unittest import mock

from django.test import SimpleTestCase

from ai_gateway.client import ProviderError
from ai_gateway.gateway import NoAnswer, ask
from ai_gateway.ledger import MemoryLedger
from ai_gateway.waiting import wait_for_room
from ai_traces import attributes as names
from ai_traces.findings import findings
from ai_traces.spans import keep, root

from .helpers import BODY, Clock, FakeModels, call, chat, deployment, read, route


@mock.patch('ai_gateway.gateway.logger')
class GatewayTraceTests(SimpleTestCase):

    def setUp(self):
        self.clock = Clock()
        self.ledger = MemoryLedger()

    def trace(self, route, check=read, **scripts):
        with keep() as traces, root('intake', 'invoke_workflow problem_intake'):
            try:
                ask(route, BODY, check, ledger=self.ledger, send=FakeModels(self.clock, **scripts), clock=self.clock)
            except NoAnswer:
                pass
        return traces[0]

    def test_the_first_model_fails_and_the_second_answers(self, _logger):
        answer = {
            **chat('plomero', tokens=(1_270, 160), model='openai/b'),
            'choices': [{'finish_reason': 'stop'}],
        }
        answer['usage']['completion_tokens_details'] = {'reasoning_tokens': 90}
        trace = self.trace(
            route(deployment('a'), deployment('b')), a=[ProviderError('rate_limited', 'org_secreta', status=429)], b=[answer],
        )
        self.assertEqual((trace['model_calls'], trace['input_tokens'], trace['output_tokens']), (2, 1_270, 160))
        _whole, gateway, first, second = trace['spans']
        self.assertEqual((gateway['name'], first['name'], second['name']), ('gateway intake', 'chat modelo-a', 'chat modelo-b'))
        self.assertEqual((first['parent'], second['parent'], second['kind']), (gateway['id'], gateway['id'], 'client'))
        self.assertEqual(gateway['attributes'][names.DEPLOYMENT], 'b')
        self.assertEqual(len(gateway['attributes'][names.REQUEST_ID]), 36)
        common = {names.OPERATION: 'chat', names.PROVIDER: 'prueba', names.MAX_TOKENS: 100}
        self.assertEqual(first['attributes'], {
            **common, names.REQUEST_MODEL: 'modelo-a', names.DEPLOYMENT: 'a', names.ATTEMPT: 1,
            names.ERROR: 'rate_limited', names.HTTP_STATUS: 429,
        })
        self.assertEqual(second['attributes'], {
            **common, names.REQUEST_MODEL: 'modelo-b', names.DEPLOYMENT: 'b', names.ATTEMPT: 2,
            names.RESPONSE_MODEL: 'openai/b', names.INPUT_TOKENS: 1_270, names.OUTPUT_TOKENS: 160,
            names.REASONING_TOKENS: 90, names.FINISH_REASONS: ['stop'],
        })
        # El 429 de Groq trae el id de la organización: el detalle de un error no pasa de aquí.
        self.assertNotIn('org_secreta', str(trace))

    def test_an_answer_that_is_no_use_says_what_it_spent(self, _logger):
        trace = self.trace(route(deployment('a')), a=[chat('mala', tokens=(900, 100))])
        _whole, gateway, call_span = trace['spans']
        self.assertEqual(call_span['attributes'][names.ERROR], 'invalid_output')
        self.assertEqual((trace['input_tokens'], trace['output_tokens']), (900, 100))
        # Y el motivo de la pasarela es el del último intento, no el nombre de su excepción.
        self.assertEqual(gateway['attributes'][names.ERROR], 'invalid_output')
        self.assertEqual([finding['code'] for finding in findings(trace['spans'])], ['model_failed'])

    def test_the_rule_that_an_answer_breaks_has_a_name(self, _logger):
        def check(_payload):
            raise ProviderError('invalid_output', 'dice 1082945673', rule='figures_not_in_passages')

        trace = self.trace(route(deployment('a')), check, a=[chat('plomero')])
        _whole, gateway, call_span = trace['spans']
        for step in (gateway, call_span):
            self.assertEqual(step['attributes'][names.ERROR], 'figures_not_in_passages')
        self.assertNotIn('1082945673', str(trace))
        # The ledger has its own list of outcomes.
        self.assertEqual(self.ledger.calls[0].outcome, 'invalid_output')

    def test_nobody_could_be_asked(self, _logger):
        self.ledger.calls = [call('a', ago=5, input_tokens=2_000), call('b', ago=3_600)]
        trace = self.trace(route(deployment('a', tokens_per_minute=1_000), deployment('b', requests_per_day=1)))
        _whole, gateway = trace['spans']
        self.assertEqual(gateway['attributes'][names.ERROR], 'cooling_down')
        self.assertEqual(gateway['attributes'][names.STATES], ['a=minute_limit', 'b=daily_limit'])
        self.assertEqual(trace['model_calls'], 0)

    def test_the_wait_for_the_minute(self, _logger):
        self.ledger.calls = [call('a', ago=40, input_tokens=950)]
        one = route(deployment('a', tokens_per_minute=1_000))
        with keep() as traces, root('agent', 'invoke_agent hiring_agent'):
            wait_for_room(one, 200, self.clock() + timedelta(seconds=40), self.ledger, self.clock, self.clock.advance)
        [_whole, waited] = traces[0]['spans']
        self.assertEqual((waited['name'], waited['attributes']), ('wait_for_room', {names.ROUTE: 'intake'}))
