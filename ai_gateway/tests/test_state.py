"""
Si un modelo puede contestar ahora, sacado de sus últimas llamadas (sin base).

Cada prueba pone las llamadas a mano: así se ve qué fila decide.
"""
from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from ai_gateway.state import (
    CIRCUIT_OPEN, COOLING_DOWN, DAILY_LIMIT, HALF_OPEN, MINUTE_LIMIT, PENDING, READY, TOO_LONG, state_of, used_share,
)

from .helpers import NOW, call, deployment

HOUR = 3600


class QuotaTests(SimpleTestCase):

    def test_without_calls_or_limits_it_is_ready(self):
        self.assertEqual(state_of(deployment('a'), [], NOW, needed=5_000).name, READY)
        self.assertEqual(state_of(deployment('a', requests_per_day=1), [], NOW).name, READY)

    def test_the_requests_of_a_day(self):
        model = deployment('a', requests_per_day=3)
        calls = [call(ago=20 * HOUR), call(ago=10 * HOUR), call(ago=HOUR)]
        state = state_of(model, calls, NOW)
        self.assertEqual(state.name, DAILY_LIMIT)
        # Vuelve cuando la más vieja cumple 24 horas: dentro de 4.
        self.assertEqual(state.until, NOW + timedelta(hours=4))
        self.assertEqual(state_of(model, calls[1:], NOW).name, READY)

    def test_midnight_does_not_give_the_day_back(self):
        # 23:50 en Colombia: se gasta el día entero. Con días de calendario, a las 00:10
        # habría otras tantas, y el proveedor las devuelve de una en una.
        spent = datetime(2026, 12, 24, 4, 50, tzinfo=timezone.utc)
        after_midnight = spent + timedelta(minutes=20)
        calls = [call(now=spent) for _ in range(3)]
        self.assertEqual(state_of(deployment('a', requests_per_day=3), calls, after_midnight).name, DAILY_LIMIT)

    def test_the_tokens_of_a_day(self):
        model = deployment('a', tokens_per_day=1_000)
        calls = [call(ago=5 * HOUR, input_tokens=600), call(ago=2 * HOUR, input_tokens=200, output_tokens=100)]
        self.assertEqual(state_of(model, calls, NOW, needed=100).name, READY)
        state = state_of(model, calls, NOW, needed=101)
        self.assertEqual((state.name, state.until), (DAILY_LIMIT, NOW + timedelta(hours=19)))

    def test_the_last_minute(self):
        model = deployment('a', requests_per_minute=2)
        state = state_of(model, [call(ago=50), call(ago=10)], NOW)
        self.assertEqual((state.name, state.until), (MINUTE_LIMIT, NOW + timedelta(seconds=10)))
        self.assertEqual(state_of(model, [call(ago=61), call(ago=10)], NOW).name, READY)

    def test_a_call_on_its_way_counts_what_it_could_spend(self):
        model = deployment('a', tokens_per_minute=8_000)
        on_its_way = [call(ago=1, outcome=PENDING, reserved_tokens=2_300) for _ in range(3)]
        self.assertEqual(state_of(model, on_its_way, NOW, needed=2_300).name, MINUTE_LIMIT)
        # Contestadas gastaron menos de lo reservado, y cabe otra.
        answered = [call(ago=1, reserved_tokens=2_300, input_tokens=1_270, output_tokens=160) for _ in range(3)]
        self.assertEqual(state_of(model, answered, NOW, needed=2_300).name, READY)

    def test_what_a_failed_call_counts(self):
        # Sin noticia de lo gastado, la que pudo llegar al modelo cuenta entera; la rechazada, nada.
        for outcome, tokens in (('timeout', 500), ('bad_response', 500), ('rate_limited', 0), ('unreachable', 0)):
            with self.subTest(outcome=outcome):
                self.assertEqual(call(outcome=outcome, reserved_tokens=500).tokens, tokens)

    def test_a_request_that_never_fits_is_not_a_matter_of_waiting(self):
        for limits in ({'tokens_per_minute': 8_000}, {'context_window': 8_000}):
            with self.subTest(limits=limits):
                state = state_of(deployment('a', **limits), [], NOW, needed=8_001)
                self.assertEqual((state.name, state.until, state.usable), (TOO_LONG, None, False))

    def test_the_share_of_the_day_is_the_one_closer_to_its_end(self):
        model = deployment('a', requests_per_day=10, tokens_per_day=1_000)
        self.assertEqual(used_share(model, []), 0)
        self.assertEqual(used_share(model, [call(input_tokens=50)]), 0.1)
        self.assertEqual(used_share(model, [call(input_tokens=700)]), 0.7)


class PauseTests(SimpleTestCase):

    def test_a_429_lasts_what_the_provider_said(self):
        limited = call(ago=10, outcome='rate_limited', retry_at=NOW + timedelta(seconds=20))
        state = state_of(deployment('a'), [limited], NOW)
        self.assertEqual((state.name, state.until), (COOLING_DOWN, NOW + timedelta(seconds=20)))
        self.assertEqual(state_of(deployment('a'), [limited], NOW + timedelta(seconds=20)).name, READY)


class CircuitBreakerTests(SimpleTestCase):

    def setUp(self):
        self.model = deployment('a')

    def failures(self, number, last_ago=5, outcome='timeout', **fields):
        return [call(ago=last_ago + number - 1 - index, outcome=outcome, **fields) for index in range(number)]

    def test_it_opens_at_the_third_failure_in_a_row(self):
        self.assertEqual(state_of(self.model, self.failures(2), NOW).name, READY)
        state = state_of(self.model, self.failures(3), NOW)
        self.assertEqual((state.name, state.until), (CIRCUIT_OPEN, NOW + timedelta(seconds=55)))

    def test_the_wait_starts_when_the_call_ended(self):
        state = state_of(self.model, self.failures(3, last_ago=12, latency_ms=12_000), NOW)
        self.assertEqual(state.until, NOW + timedelta(seconds=60))

    def test_each_new_failure_doubles_the_wait_up_to_fifteen_minutes(self):
        for number, seconds in ((3, 60), (4, 120), (5, 240), (6, 480), (7, 900), (40, 900)):
            with self.subTest(number=number):
                state = state_of(self.model, self.failures(number, last_ago=0), NOW)
                self.assertEqual(state.until, NOW + timedelta(seconds=seconds))

    def test_after_the_wait_one_request_tries_it(self):
        failures = self.failures(3, last_ago=70)
        state = state_of(self.model, failures, NOW)
        self.assertEqual((state.name, state.usable), (HALF_OPEN, True))
        # Mientras esa petición espera, las demás no pasan.
        trying = failures + [call(ago=2, outcome=PENDING)]
        self.assertEqual(state_of(self.model, trying, NOW).name, CIRCUIT_OPEN)
        self.assertEqual(state_of(self.model, failures + [call(ago=1)], NOW).name, READY)

    def test_a_process_that_died_while_trying_does_not_close_the_door_forever(self):
        calls = self.failures(3, last_ago=500) + [call(ago=300, outcome=PENDING)]
        self.assertEqual(state_of(self.model, calls, NOW).name, HALF_OPEN)

    def test_an_answer_starts_the_count_again(self):
        calls = [call(ago=9, outcome='timeout'), call(ago=8, outcome='timeout'), call(ago=7), call(ago=6, outcome='timeout')]
        self.assertEqual(state_of(self.model, calls, NOW).name, READY)

    def test_only_what_says_something_about_the_model_counts(self):
        for outcome, status, opens in (
            ('unreachable', None, True), ('bad_response', None, True), ('http_error', 503, True),
            ('http_error', 401, True), ('http_error', 400, False), ('http_error', 422, False),
            ('invalid_output', None, False), ('rate_limited', 429, False),
        ):
            with self.subTest(outcome=outcome, status=status):
                state = state_of(self.model, self.failures(3, outcome=outcome, http_status=status), NOW)
                self.assertEqual(state.name, CIRCUIT_OPEN if opens else READY)
