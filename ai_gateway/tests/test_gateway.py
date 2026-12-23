"""ask(): prueba modelos hasta que uno da una respuesta que sirve, y apunta cada intento."""
from datetime import timedelta
from unittest import mock

from django.test import SimpleTestCase, override_settings

from ai_gateway.client import ProviderError, Reply
from ai_gateway.gateway import NoAnswer, ask
from ai_gateway.ledger import MemoryLedger
from ai_gateway.routes import get_route

from .helpers import BODY, Clock, FakeModels, call, chat, deployment, read, route

TIMEOUT = (ProviderError('timeout'), 60)


@mock.patch('ai_gateway.gateway.logger')
class AskTests(SimpleTestCase):

    def setUp(self):
        self.clock = Clock()
        self.ledger = MemoryLedger()

    def ask(self, route, models, body=BODY):
        return ask(route, body, read, ledger=self.ledger, send=models, clock=self.clock)

    def outcomes(self):
        return [(row.deployment, row.outcome) for row in self.ledger.calls]

    def test_the_first_model_answers(self, logger):
        models = FakeModels(self.clock, a=[chat('plomero', tokens=(1_270, 160), model='openai/a')], b=[chat()])
        answer = self.ask(route(deployment('a'), deployment('b')), models)
        self.assertEqual((answer.value, answer.deployment.id, answer.model), ('plomero', 'a', 'openai/a'))
        self.assertEqual((answer.input_tokens, answer.output_tokens), (1_270, 160))
        self.assertEqual(models.asked, ['a'])
        row = self.ledger.calls[0]
        self.assertEqual((row.outcome, row.tokens, row.latency_ms), ('ok', 1_430, 500.0))
        logger.warning.assert_not_called()

    def test_every_failure_goes_to_the_next_model(self, logger):
        for error in (
            ProviderError('timeout'), ProviderError('unreachable'), ProviderError('bad_response'),
            ProviderError('http_error', status=503), ProviderError('http_error', status=400),
            ProviderError('rate_limited', retry_after=30, status=429),
        ):
            self.setUp()
            with self.subTest(reason=error.reason, status=error.status):
                answer = self.ask(
                    route(deployment('a'), deployment('b')), FakeModels(self.clock, a=[error], b=[chat('plomero')]),
                )
                self.assertEqual((answer.value, answer.deployment.id), ('plomero', 'b'))
                self.assertEqual(self.outcomes(), [('a', error.reason), ('b', 'ok')])
                self.assertEqual([attempt.outcome for attempt in answer.attempts], [error.reason, 'ok'])

    def test_an_answer_that_is_no_use_goes_to_the_next_and_counts_its_tokens(self, logger):
        models = FakeModels(self.clock, a=[chat('mala', tokens=(900, 100))], b=[chat('plomero')])
        self.assertEqual(self.ask(route(deployment('a'), deployment('b')), models).value, 'plomero')
        self.assertEqual((self.ledger.calls[0].outcome, self.ledger.calls[0].tokens), ('invalid_output', 1_000))

    def test_a_429_is_not_asked_again_until_its_time(self, logger):
        models = FakeModels(self.clock, a=[ProviderError('rate_limited', retry_after=30), chat('de a')], b=[chat('de b')])
        two = route(deployment('a'), deployment('b'))
        self.assertEqual([self.ask(two, models).value for _ in range(3)], ['de b'] * 3)
        self.assertEqual(models.asked, ['a', 'b', 'b', 'b'])
        self.clock.advance(30)
        self.assertEqual(self.ask(two, models).value, 'de a')

    def test_a_429_that_does_not_say_how_long(self, logger):
        models = FakeModels(self.clock, a=[ProviderError('rate_limited')])
        with self.assertRaises(NoAnswer):
            self.ask(route(deployment('a')), models)
        self.assertEqual(self.ledger.calls[0].retry_at, self.clock() + timedelta(seconds=60))

    def test_what_the_provider_says_cannot_break_the_row(self, logger):
        # Las columnas de los nombres tienen 100 caracteres y el libro no mira más allá de un día.
        long_name, no_name = chat(model='m' * 500), chat(model=['raro'])
        models = FakeModels(self.clock, a=[long_name, no_name, ProviderError('rate_limited', retry_after=10**15)])
        self.assertEqual(self.ask(route(deployment('a')), models).model, 'm' * 100)
        self.assertEqual(self.ask(route(deployment('a')), models).model, 'modelo-a')
        with self.assertRaises(NoAnswer):
            self.ask(route(deployment('a')), models)
        self.assertEqual(self.ledger.calls[-1].retry_at, self.clock.now + timedelta(days=1))

    def test_a_model_down_stops_costing_time(self, logger):
        # Las tres primeras peticiones esperan a que venza; las siguientes van directas al respaldo.
        models = FakeModels(self.clock, a=[(ProviderError('timeout'), 12)], b=[chat('plomero')])
        two = route(deployment('a'), deployment('b'))
        for _ in range(6):
            self.assertEqual(self.ask(two, models).value, 'plomero')
        self.assertEqual(models.asked, ['a', 'b'] * 3 + ['b'] * 3)

    def test_each_model_gets_one_try_per_request(self, logger):
        models = FakeModels(self.clock, a=[ProviderError('unreachable')], b=[ProviderError('http_error', status=500)])
        with self.assertRaises(NoAnswer) as caught:
            self.ask(route(deployment('a'), deployment('b')), models)
        self.assertEqual(models.asked, ['a', 'b'])
        self.assertEqual(caught.exception.reason, 'http_error')
        self.assertEqual(self.ledger.turned_away, [])

    def test_the_deadline_covers_all_the_attempts(self, logger):
        models = FakeModels(self.clock, a=[TIMEOUT], b=[TIMEOUT], c=[TIMEOUT], d=[chat()])
        four = route(*(deployment(name) for name in 'abcd'), attempt_timeout=12, patience=6, deadline=14)
        with self.assertRaises(NoAnswer) as caught:
            self.ask(four, models)
        # 6 segundos para cada uno de los dos primeros; con los 2 que quedan no se pregunta al tercero.
        self.assertEqual((models.asked, models.timeouts), (['a', 'b'], [6, 6]))
        self.assertEqual(caught.exception.reason, 'timeout')

    def test_the_last_one_gets_more_time(self, logger):
        for deadline, timeouts in ((30, [5, 12]), (15, [5, 10])):
            self.setUp()
            models = FakeModels(self.clock, a=[TIMEOUT], b=[TIMEOUT])
            with self.subTest(deadline=deadline), self.assertRaises(NoAnswer):
                self.ask(route(deployment('a'), deployment('b'), attempt_timeout=12, patience=5, deadline=deadline), models)
            self.assertEqual(models.timeouts, timeouts)

    def test_a_model_without_quota_is_skipped_without_asking(self, logger):
        self.ledger.calls = [call('a', ago=60), call('a', ago=50)]
        models = FakeModels(self.clock, a=[chat('de a')], b=[chat('de b')])
        answer = self.ask(route(deployment('a', requests_per_day=2), deployment('b')), models)
        self.assertEqual((answer.value, models.asked), ('de b', ['b']))

    def test_when_nobody_can_be_asked(self, logger):
        spent = [call('a', ago=60), call('b', ago=60)]
        one_a_day, one_a_minute = deployment('a', requests_per_day=1), deployment('b', requests_per_minute=1)
        for calls, models, body, reason in (
            (spent, [one_a_day, deployment('b', requests_per_day=1)], BODY, 'daily_limit'),
            ([call('a', ago=60), call('b', ago=5)], [one_a_day, one_a_minute], BODY, 'cooling_down'),
            ([], [deployment('a', tokens_per_minute=50)], BODY, 'too_long'),
        ):
            self.ledger = MemoryLedger(calls)
            with self.subTest(reason=reason), self.assertRaises(NoAnswer) as caught:
                self.ask(route(*models), FakeModels(self.clock), body)
            self.assertEqual((caught.exception.reason, caught.exception.attempts), (reason, ()))
            self.assertEqual(self.ledger.turned_away, [reason])
            self.assertEqual(len(self.ledger.calls), len(calls))

    def test_the_strategy_chooses_among_the_ones_left(self, logger):
        models = FakeModels(self.clock, a=[chat('de a')], b=[ProviderError('unreachable'), chat('de b')], c=[chat('de c')])
        three = route(deployment('a'), deployment('b'), deployment('c'), strategy='round_robin')
        self.assertEqual([self.ask(three, models).value for _ in range(4)], ['de a', 'de c', 'de a', 'de b'])

    def test_the_log_names_the_model_and_the_reason_and_never_the_text(self, logger):
        models = FakeModels(self.clock, a=[ProviderError('http_error', '503', status=503)], b=[chat()])
        self.ask(route(deployment('a'), deployment('b')), models)
        message = logger.warning.call_args.args[0] % logger.warning.call_args.args[1:]
        self.assertEqual(message, 'Gateway, route intake: a did not answer (http_error: 503)')


@override_settings(
    LLM_BASE_URL='https://api.groq.com/openai/v1', LLM_MODEL='openai/gpt-oss-20b', LLM_API_KEY='clave-falsa',
    LLM_REASONING_EFFORT='low', LLM_FALLBACKS=['groq:gpt-oss-120b'], LLM_TIMEOUT_SECONDS=12,
)
class RequestTests(SimpleTestCase):

    def test_each_model_gets_its_name_and_its_time(self):
        with mock.patch('ai_gateway.gateway.post_chat', side_effect=[
            ProviderError('http_error', '503', status=503), Reply(chat('plomero'), remaining_requests=61),
        ]) as post, self.assertLogs('ai_gateway.gateway', 'WARNING'):
            answer = ask(get_route('intake'), BODY, read, ledger=MemoryLedger())
        self.assertEqual(answer.value, 'plomero')
        sent = [posted.args for posted in post.call_args_list]
        self.assertEqual([args[2]['model'] for args in sent], ['openai/gpt-oss-20b', 'openai/gpt-oss-120b'])
        self.assertEqual([args[3] for args in sent], [5, 12])
        for base_url, key, body, _ in sent:
            self.assertEqual((base_url, key), ('https://api.groq.com/openai/v1', 'clave-falsa'))
            self.assertEqual({**body, 'model': None}, {**BODY, 'model': None, 'reasoning_effort': 'low'})
        self.assertNotIn('model', BODY)
