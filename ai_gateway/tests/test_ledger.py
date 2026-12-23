"""El libro de llamadas en PostgreSQL, y que el de memoria hace lo mismo (con base de datos: necesita PostGIS)."""
import uuid
from datetime import timedelta

from django.test import TestCase

from ai_gateway.client import ProviderError
from ai_gateway.gateway import NoAnswer, ask
from ai_gateway.ledger import DatabaseLedger, MemoryLedger
from ai_gateway.models import ModelCall
from ai_gateway.state import DAY

from .helpers import BODY, NOW, Clock, FakeModels, chat, deployment, read, route

A, B = deployment('a', requests_per_day=2), deployment('b')


class DatabaseLedgerTests(TestCase):

    def setUp(self):
        self.ledger = DatabaseLedger()

    def open(self, model=A, now=NOW, attempt=1):
        return self.ledger.open(uuid.uuid4(), 'intake', model, attempt, 2_300, now)

    def test_a_call_is_there_before_its_answer(self):
        ticket = self.open()
        [call] = self.ledger.recent([A], NOW - DAY)['a']
        self.assertEqual((call.outcome, call.tokens, call.started_at), ('pending', 2_300, NOW))
        self.ledger.close(ticket, 'ok', 640.5, http_status=200, input_tokens=1_270, output_tokens=160,
                          response_model='openai/a', remaining_requests=61)
        [call] = self.ledger.recent([A], NOW - DAY)['a']
        self.assertEqual((call.outcome, call.tokens, call.latency_ms), ('ok', 1_430, 640.5))
        row = ModelCall.objects.get()
        self.assertEqual((row.provider, row.request_model, row.response_model), ('prueba', 'modelo-a', 'openai/a'))
        self.assertEqual((row.http_status, row.remaining_requests, row.retry_at), (200, 61, None))

    def test_only_the_calls_of_those_models_in_that_time_oldest_first(self):
        for model, ago in ((A, 1), (A, 5), (B, 3), (A, 24 * 3600), (A, 90_000)):
            self.open(model, NOW - timedelta(seconds=ago))
        self.assertEqual(
            [(NOW - call.started_at).total_seconds() for call in self.ledger.recent([A], NOW - DAY)['a']], [5, 1],
        )
        self.assertEqual(self.ledger.recent([deployment('c')], NOW - DAY), {'c': []})

    def test_a_request_nobody_took_does_not_count_for_any_model(self):
        self.ledger.turn_away(uuid.uuid4(), 'intake', 'daily_limit', NOW)
        self.assertEqual(self.ledger.recent([A, B], NOW - DAY), {'a': [], 'b': []})
        row = ModelCall.objects.get()
        self.assertEqual((row.attempt, row.deployment, row.outcome), (0, '', 'daily_limit'))


class SameDecisionsTests(TestCase):

    def test_the_database_and_the_memory_ledger_decide_the_same(self):
        def run(ledger):
            clock = Clock()
            models = FakeModels(
                clock, a=[chat('de a'), ProviderError('rate_limited', retry_after=40)], b=[chat('de b'), chat('mala')],
            )
            seen = []
            for seconds in (0, 5, 30, 60, 3600):
                clock.advance(seconds)
                with self.subTest(ledger=type(ledger).__name__, seconds=seconds):
                    try:
                        seen.append(ask(route(A, B), BODY, read, ledger=ledger, send=models, clock=clock).value)
                    except NoAnswer as error:
                        seen.append(error.reason)
            return seen, models.asked

        with self.assertLogs('ai_gateway.gateway', 'WARNING'):
            in_memory, in_database = run(MemoryLedger()), run(DatabaseLedger())
        self.assertEqual(in_database, in_memory)
        # a contesta, da un 429 y con dos llamadas acaba su día; b contesta una vez y luego no sirve.
        self.assertEqual(in_memory, (['de a', 'de b', 'invalid_output', 'invalid_output', 'invalid_output'], ['a', 'a', 'b', 'b', 'b', 'b']))
        self.assertEqual(ModelCall.objects.filter(deployment='a').count(), 2)
        # Los dos intentos de una petición llevan el mismo identificador.
        second = ModelCall.objects.get(deployment='a', outcome='rate_limited')
        self.assertEqual(ModelCall.objects.get(request_id=second.request_id, attempt=2).deployment, 'b')
