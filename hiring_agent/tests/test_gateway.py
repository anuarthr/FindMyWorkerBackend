"""Who decides in the app: the model through the gateway and, when it cannot, the rules. No network and no database."""
import json
from dataclasses import replace
from datetime import timedelta

from django.test import SimpleTestCase, override_settings

from ai_gateway.client import ProviderError
from ai_gateway.catalog import find
from ai_gateway.client import Reply as Posted
from ai_gateway.gateway import NoAnswer
from ai_gateway.ledger import MemoryLedger
from ai_gateway.routes import Route
from ai_gateway.tests.helpers import Clock, deployment
from ai_gateway.tests.helpers import call as past_call
from ai_gateway.tokens import CHARS_PER_TOKEN
from hiring_agent import memory, store, tools
from hiring_agent.deciders import ToolCallingModel
from hiring_agent.eval.memory import load, replay
from hiring_agent.eval.world import World
from hiring_agent.gateway import MODEL_SECONDS, MODEL_STEPS, RULES_STEPS, GatewayModel, ModelThenRules, agent_model
from hiring_agent.loop import MAX_STEPS, Conversation, run_turn

from .test_loop import SEARCH_PLUMBER, call, propose

WEB_WAITS = 60
PROPOSE = propose((102, 'Cobra 35.000 pesos'))


def says(*calls, text=None):
    """The JSON of a provider with a text, or with some calls."""
    message = {'role': 'assistant', 'content': text}
    if calls:
        message['tool_calls'] = [
            {'id': f'call_{number}', 'type': 'function', 'function': {'name': item.name, 'arguments': item.arguments}}
            for number, item in enumerate(calls)
        ]
    return {'choices': [{'message': message}], 'usage': {'prompt_tokens': 900, 'completion_tokens': 60}}


class Provider:
    """Answers with the next item, a JSON or an error, alone or with the seconds it takes. The last one repeats."""

    def __init__(self, clock, *script):
        self.clock, self.script = clock, list(script)
        self.bodies, self.timeouts = [], []

    def __call__(self, _deployment, body, timeout):
        item = self.script[min(len(self.bodies), len(self.script) - 1)]
        self.bodies.append(json.loads(json.dumps(body)))
        self.timeouts.append(timeout)
        item, seconds = item if isinstance(item, tuple) else (item, 1)
        self.clock.advance(min(seconds, timeout))
        if seconds > timeout:
            raise ProviderError('timeout')
        if isinstance(item, Exception):
            raise item
        return Posted(item)


class TurnTests(SimpleTestCase):

    def setUp(self):
        self.clock = Clock()
        self.start = self.clock.now
        self.ledger = MemoryLedger()
        self.conversation = Conversation()

    def turn(self, *script, text='Se me tapó el sanitario', **limits):
        self.provider = Provider(self.clock, *script)
        route = Route('agent', (deployment('a', **limits),))
        self.model = GatewayModel(
            route, ledger=self.ledger, send=self.provider, clock=self.clock, sleep=self.clock.advance,
        )
        self.decider = ModelThenRules(self.conversation, self.model)
        return run_turn(text, self.decider, World(), self.conversation)

    @property
    def lasted(self):
        return (self.clock.now - self.start).total_seconds()

    def assertByTheRules(self, turn, reason, requests):
        self.assertEqual((self.decider.reason, self.model.requests), (reason, requests))
        self.assertEqual(turn.kind, 'proposal')
        # A reason of theirs is the worker's own data.
        self.assertTrue(turn.proposal.options[0].reason.startswith('Calificación'))
        self.assertLessEqual(turn.model_calls, MODEL_STEPS + RULES_STEPS)

    def test_the_model_finishes_the_turn(self):
        turn = self.turn(says(SEARCH_PLUMBER), says(PROPOSE))
        self.assertEqual((turn.kind, turn.proposal.options[0].reason), ('proposal', 'Cobra 35.000 pesos'))
        self.assertEqual((self.decider.reason, self.model.requests), ('', 2))
        self.assertEqual((turn.prompt_tokens, turn.completion_tokens), (1_800, 120))
        self.assertEqual([item.outcome for item in self.ledger.calls], ['ok', 'ok'])

    def test_it_asks_what_was_measured(self):
        """The evaluation goes straight to the provider: the gateway may only add what the route decides."""
        self.turn(says(text='¿Qué parte del baño?'))

        class Measured(ToolCallingModel):
            def post(self, body):
                self.body = json.loads(json.dumps(body))
                return says(text='Hola')

        measured = Measured('https://llm.invalid/v1', 'clave-falsa', 'openai/gpt-oss-20b', 5, 'low')
        run_turn('Se me tapó el sanitario', measured, World())
        del measured.body['model'], measured.body['reasoning_effort']
        self.assertEqual(self.provider.bodies[0], measured.body)

    def test_without_quota_nobody_is_asked(self):
        self.ledger.calls = [past_call('a', ago=3_600) for _ in range(5)]
        turn = self.turn(says(SEARCH_PLUMBER), requests_per_day=5)
        self.assertByTheRules(turn, 'daily_limit', 0)
        self.assertEqual((self.provider.bodies, self.ledger.turned_away), ([], ['daily_limit']))

    def test_a_model_that_fails_halfway_leaves_the_turn_to_the_rules(self):
        turn = self.turn(says(call(tools.SEARCH, consulta='sanitario', zona='gaira')), ProviderError('timeout'))
        self.assertByTheRules(turn, 'timeout', 2)
        # They look for themselves: they were measured that way.
        self.assertEqual([step.tool for step in turn.steps], [tools.SEARCH, tools.SEARCH, tools.PROPOSE])

    def test_the_draft_of_the_rules_is_for_the_worker(self):
        """The conversation of 2026-12-24 with the real model, which ran out of quota in the last message."""
        job, late = 'Se me tapó el sanitario y el agua se está devolviendo', 'el último me dejó esperando dos horas'
        self.turn(says(SEARCH_PLUMBER), says(PROPOSE), text=job)
        self.turn(says(text='Marta P.'), text='¿Cuál de ellos cobra menos por hora?')
        turn = self.turn(ProviderError('timeout'), text=f'Mejor uno puntual, {late}')
        self.assertByTheRules(turn, 'timeout', 1)
        self.assertEqual(turn.proposal.description, f'{job}. Mejor uno puntual, {late}.')
        self.assertEqual(turn.proposal.quality, 'puntualidad')

    def test_an_answer_that_says_nothing_is_not_an_answer(self):
        for payload, reason in (
            (says(text=' '), 'invalid_output'), ({'choices': []}, 'bad_response'), (['?'], 'bad_response'),
            ({'choices': [{'message': {'tool_calls': [{'id': 'a1'}]}}]}, 'bad_response'),
            ({'choices': [{'message': {'content': ['Hola']}}]}, 'bad_response'),
        ):
            with self.subTest(payload=payload):
                self.setUp()
                self.assertByTheRules(self.turn(payload), reason, 1)
                self.assertEqual(self.ledger.calls[0].outcome, reason)

    def test_what_the_database_would_refuse_is_taken_out(self):
        """PostgreSQL keeps no JSON with the character zero or half an emoji, and the log is kept as it comes."""
        broken = says(call(tools.SEARCH, consulta='sanitario'), text='Voy a buscar \N{WRENCH}\0\ud83d')
        asked = broken['choices'][0]['message']['tool_calls'][0]
        asked['id'], asked['function']['arguments'] = 'call\0_1\ud83d', '{"consulta": "sani\ud83dtario\0"}'
        self.assertEqual(self.turn(broken, says(PROPOSE)).kind, 'proposal')
        kept = self.conversation.messages[2]
        self.assertEqual((kept['content'], kept['tool_calls'][0]['id']), ('Voy a buscar \N{WRENCH}', 'call_1'))
        self.assertEqual(kept['tool_calls'][0]['function']['arguments'], '{"consulta": "sanitario"}')
        self.assertEqual(self.conversation.messages[3]['tool_call_id'], 'call_1')

    def test_an_http_error_is_asked_again_once(self):
        broken = ProviderError('http_error', '400', status=400)
        turn = self.turn(broken, says(SEARCH_PLUMBER), says(PROPOSE))
        self.assertEqual((turn.kind, self.decider.reason, self.model.requests), ('proposal', '', 3))
        self.setUp()
        self.assertByTheRules(self.turn(broken), 'http_error', 2)

    def test_the_model_has_the_steps_it_was_measured_with(self):
        """The evaluation gives it MAX_STEPS. With fewer here, its longest turns would end by the rules."""
        searches = [
            says(call(tools.SEARCH, consulta=f'sanitario {number}', oficio='PLUMBER')) for number in range(MAX_STEPS - 1)
        ]
        turn = self.turn(*searches, says(PROPOSE))
        self.assertEqual((turn.kind, self.decider.reason, self.model.requests), ('proposal', '', MAX_STEPS))

    def test_the_rules_always_have_steps_left_to_finish(self):
        """Also when they need all of them: with something that only the reviews tell."""
        searches = [says(call(tools.SEARCH, consulta=f'sanitario {number}')) for number in range(MAX_STEPS)]
        turn = self.turn(*searches, text='Se me tapó el sanitario y quiero un plomero puntual')
        self.assertByTheRules(turn, 'step_limit', MODEL_STEPS)
        self.assertEqual([step.tool for step in turn.steps[MODEL_STEPS:]], [tools.SEARCH, tools.REVIEWS, tools.PROPOSE])
        self.assertEqual(turn.model_calls, MODEL_STEPS + RULES_STEPS)

    def test_without_a_second_look_the_proposal_of_the_model_stands(self):
        """With the reviews already read, that call is the heaviest one, and the minute may not have room for it."""
        doubtful = says(call(tools.PROPOSE, descripcion='Arreglar una lámpara', opciones=[
            {'trabajador_id': 201, 'razon': 'Explica bien', 'cumple': 'si', 'prueba': 'Encontró el corto en diez minutos'},
        ]))
        turn = self.turn(
            says(call(tools.SEARCH, consulta='lámpara', oficio='ELECTRICIAN')), says(call(tools.REVIEWS, trabajador_ids=[201])),
            doubtful, ProviderError('timeout'), text='Se dañó una lámpara y quiero un electricista puntual',
        )
        self.assertEqual([step.outcome for step in turn.steps], ['ok', 'ok', 'questioned', 'ok'])
        self.assertEqual((turn.kind, self.decider.reason, self.model.requests), ('proposal', '', 4))
        option = turn.proposal.options[0]
        self.assertEqual((option.reason, option.meets), ('Explica bien', 'si'))
        # Each call has its own id: a provider reads the whole conversation later.
        ids = [item['id'] for message in self.conversation.messages for item in message.get('tool_calls') or ()]
        self.assertNotIn(ids[-1], ids[:-1])

    def test_a_turn_ends_before_the_web_stops_waiting(self):
        """The slowest one: every answer takes almost all the time it has."""
        searches = [(says(call(tools.SEARCH, consulta=f'sanitario {number}')), 11.9) for number in range(MAX_STEPS)]
        self.assertByTheRules(self.turn(*searches), 'timeout', 4)
        self.assertLess(self.provider.timeouts[-1], 5)
        self.assertLessEqual(self.lasted, MODEL_SECONDS)
        # What is left is for the searches and the database, which this clock does not see.
        self.assertGreaterEqual(WEB_WAITS - MODEL_SECONDS, 20)
        self.assertLess(WEB_WAITS, store.LEASE.total_seconds())

    def test_without_time_for_an_answer_nobody_is_asked(self):
        """Three answers of 12.5 seconds leave 2.5: less than the least an attempt gets."""
        searches = [(says(call(tools.SEARCH, consulta=f'sanitario {number}')), 12.5) for number in range(MAX_STEPS)]
        self.provider = Provider(self.clock, *searches)
        route = Route('agent', (deployment('a'),), attempt_timeout=15)
        self.model = GatewayModel(route, ledger=self.ledger, send=self.provider, clock=self.clock)
        self.decider = ModelThenRules(self.conversation, self.model)
        self.assertByTheRules(run_turn('Se me tapó el sanitario', self.decider, World(), self.conversation), 'timeout', 3)

    def test_it_waits_for_the_quota_of_the_minute(self):
        """What was spent 40 seconds ago leaves no room until 20 from now. Nobody was turned away."""
        self.ledger.calls = [past_call('a', ago=40, input_tokens=7_900)]
        turn = self.turn(says(SEARCH_PLUMBER), says(PROPOSE), tokens_per_minute=8_000)
        self.assertEqual((turn.kind, self.decider.reason, self.lasted), ('proposal', '', 22))
        self.assertEqual(self.ledger.turned_away, [])
        # And when it is the provider who says how long.
        self.setUp()
        self.ledger.calls = [past_call('a', ago=5, outcome='rate_limited', retry_at=self.start + timedelta(seconds=9))]
        self.turn(says(SEARCH_PLUMBER), says(PROPOSE))
        self.assertEqual((self.decider.reason, self.lasted), ('', 11))

    def test_it_waits_only_if_a_whole_answer_fits_after(self):
        """Of the 40 seconds, 12 are for that answer: 28 can go in waiting, and 29 cannot."""
        for ago, reason, lasted in ((32, '', 30), (31, 'cooling_down', 0)):
            with self.subTest(ago=ago):
                self.setUp()
                self.ledger.calls = [past_call('a', ago=ago, input_tokens=7_900)]
                turn = self.turn(says(SEARCH_PLUMBER), says(PROPOSE), tokens_per_minute=8_000)
                self.assertEqual((turn.kind, self.decider.reason, self.lasted), ('proposal', reason, lasted))

    def test_the_time_is_the_same_for_all_the_waits_of_a_turn(self):
        """20 seconds for the first call. The second one would need 14 more."""
        self.ledger.calls = [past_call('a', ago=40, input_tokens=5_500), past_call('a', ago=25, input_tokens=2_400)]
        long = {**says(SEARCH_PLUMBER), 'usage': {'prompt_tokens': 4_000, 'completion_tokens': 60}}
        self.assertByTheRules(self.turn(long, says(PROPOSE), tokens_per_minute=8_000), 'cooling_down', 1)
        self.assertEqual(self.lasted, 21)

    def test_the_rules_only_read_what_the_person_said(self):
        """The warnings of the application and its notes also go as the person's turn."""
        self.turn(says(SEARCH_PLUMBER), says(PROPOSE))
        workers = self.conversation.evidence.workers
        memory.catch_up(self.conversation, {key: worker for key, worker in workers.items() if key != 101})
        self.assertIn(memory.CHANGED, self.conversation.messages[-1]['content'])
        turn = self.turn(ProviderError('timeout'), text='¿Y otro?')
        self.assertEqual(turn.steps[0].arguments['consulta'], 'Se me tapó el sanitario ¿Y otro?')

    def test_what_the_rules_did_is_a_history_that_a_provider_accepts(self):
        for text in ('Se me tapó el sanitario', '¿Y otro más barato?'):
            self.turn(ProviderError('timeout'), text=text)
        ids, answered = [], []
        for message in self.conversation.messages:
            ids += [item['id'] for item in message.get('tool_calls') or ()]
            answered += [message['tool_call_id']] if message['role'] == 'tool' else []
        self.assertEqual(ids, answered)
        self.assertEqual(len(set(ids)), 4)

    def test_without_a_model_the_rules_do_everything(self):
        self.decider = ModelThenRules(self.conversation, None, 'no_key')
        turn = run_turn('Necesito un plomero en Gaira', self.decider, World(), self.conversation)
        self.assertEqual((turn.kind, turn.model_calls), ('proposal', 2))
        greeting = Conversation()
        turn = run_turn('Hola', ModelThenRules(greeting, None, 'no_key'), World(), greeting)
        self.assertEqual((turn.kind, turn.text[-1]), ('message', '?'))


class MinuteTests(SimpleTestCase):
    """
    How much of a conversation fits in the 8,000 tokens a minute of the free quota, which
    docs/AGENT_API.md tells. No model: the scripted conversations of eval/memory.py, weighed,
    and turns that wait for room as the ones of the app.
    """

    ANSWER_TOKENS, CALL_SECONDS = 120, 1.5

    def turns(self, seconds, waits=True):
        """
        (whether there was room for all its calls, how long it took) of each turn, with that
        pause between an answer and the next message.
        """
        route, turns = Route('agent', (find('groq:gpt-oss-20b'),)), []
        for item in load():
            _, sizes = replay(item['turns'], World(), context_tokens=memory.CONTEXT_TOKENS)
            clock, ledger = Clock(), MemoryLedger()
            for calls in sizes:
                began, fits = clock(), True
                model = GatewayModel(
                    # Without time for a whole answer after it, it never waits.
                    route if waits else replace(route, attempt_timeout=MODEL_SECONDS),
                    ledger=ledger, send=self.answer(clock, calls), clock=clock, sleep=clock.advance,
                )
                try:
                    for size in calls:
                        model.post({
                            'messages': [{'role': 'user', 'content': 'x' * int(size * CHARS_PER_TOKEN)}],
                            'max_completion_tokens': ToolCallingModel.max_completion_tokens,
                        })
                except NoAnswer as error:
                    self.assertEqual(error.reason, 'cooling_down')
                    fits = False
                turns.append((fits, (clock() - began).total_seconds()))
                clock.advance(seconds)
        return turns

    def answer(self, clock, sizes):
        sizes = iter(sizes)

        def send(_deployment, _body, _timeout):
            clock.advance(self.CALL_SECONDS)
            return Posted({**says(text='Hola'), 'usage': {
                'prompt_tokens': next(sizes), 'completion_tokens': self.ANSWER_TOKENS,
            }})

        return send

    def test_who_writes_every_twenty_seconds_hardly_ever_loses_the_model(self):
        turns = self.turns(seconds=20)
        fit = sum(fits for fits, _ in turns)
        self.assertGreaterEqual(fit / len(turns), 0.9, f'{fit} of {len(turns)}')
        self.assertLessEqual(max(lasted for _, lasted in turns), MODEL_SECONDS)
        # Without waiting, one of each three loses it.
        self.assertLess(sum(fits for fits, _ in self.turns(seconds=20, waits=False)), fit)


@override_settings(
    LLM_PROVIDER='openai', LLM_API_KEY='clave-falsa', LLM_BASE_URL='https://api.groq.com/openai/v1',
    LLM_MODEL='openai/gpt-oss-20b', LLM_ROUTING='priority', HIRING_AGENT_DAILY_REQUEST_LIMIT=40,
)
class AgentModelTests(SimpleTestCase):

    def test_the_model_of_the_settings(self):
        model, reason = agent_model()
        self.assertEqual((reason, model.route.name), ('', 'agent'))
        self.assertEqual([item.model for item in model.route.deployments], ['openai/gpt-oss-20b'])

    def test_when_there_is_none_it_says_why(self):
        for settings, reason in (
            ({'LLM_API_KEY': ''}, 'no_key'), ({'LLM_PROVIDER': 'off'}, 'disabled'),
            ({'LLM_PROVIDER': 'simulated'}, 'not_recorded'), ({'HIRING_AGENT_DAILY_REQUEST_LIMIT': 0}, 'disabled'),
        ):
            with self.subTest(settings=settings), self.settings(**settings):
                self.assertEqual(agent_model(), (None, reason))
