"""Las cifras del panel, comparadas con la cuenta hecha a mano sobre unas filas (sin base)."""
from datetime import date, datetime, timedelta, timezone

from django.test import SimpleTestCase, override_settings

from ai_gateway.monitoring import daily, deployment_panel, period_summary, provider_count, requests_summary

from .helpers import NOW, call, deployment


def row(request, attempt=1, name='a', outcome='ok', at=NOW, **fields):
    return {
        'request_id': request, 'attempt': attempt, 'started_at': at, 'route': 'intake',
        'deployment': name if attempt else '', 'outcome': outcome, 'latency_ms': 500.0,
        'input_tokens': 0, 'output_tokens': 0, 'remaining_requests': None, **fields,
    }


ROWS = [
    row('1'),
    row('2', outcome='timeout'), row('2', attempt=2, name='b'),
    row('3', outcome='rate_limited'), row('3', attempt=2, name='b', outcome='http_error'), row('3', attempt=3, name='c'),
    row('4', outcome='timeout'), row('4', attempt=2, name='b', outcome='timeout'),
    row('5', attempt=0, outcome='daily_limit'),
]


class RequestsTests(SimpleTestCase):

    def test_a_request_is_all_its_attempts(self):
        self.assertEqual(requests_summary(ROWS), {
            'total': 5, 'answered': 3, 'answered_share': 0.6, 'first_try': 1, 'by_fallback': 2, 'failed': 1, 'turned_away': 1,
        })

    def test_without_requests(self):
        self.assertEqual(requests_summary([]), {
            'total': 0, 'answered': 0, 'answered_share': None, 'first_try': 0, 'by_fallback': 0, 'failed': 0, 'turned_away': 0,
        })


class DeploymentTests(SimpleTestCase):

    def test_what_it_did(self):
        rows = [
            row('1', latency_ms=400, input_tokens=1_000, output_tokens=100),
            row('2', latency_ms=600, input_tokens=2_000, output_tokens=300),
            # Un fallo no cuenta en la latencia; sus tokens sí se gastaron.
            row('3', latency_ms=12_000, outcome='invalid_output', input_tokens=1_000, output_tokens=100),
            row('4', latency_ms=12_000, outcome='timeout'),
        ]
        summary = period_summary(deployment('a', list_price=(0.5, 2.0)), rows)
        self.assertEqual(summary['outcomes'], {'ok': 2, 'invalid_output': 1, 'timeout': 1})
        self.assertEqual((summary['calls'], summary['success_rate']), (4, 0.5))
        self.assertEqual(summary['latency_ms'], {'p50': 400, 'p95': 600})
        self.assertEqual((summary['input_tokens'], summary['output_tokens']), (4_000, 500))
        # 4.000 de entrada a 0,50 dólares el millón y 500 de salida a 2.
        self.assertEqual(summary['list_price_usd'], 0.003)

    def test_a_model_without_calls_or_price(self):
        summary = period_summary(deployment('a'), [])
        self.assertEqual((summary['calls'], summary['success_rate'], summary['latency_ms'], summary['list_price_usd']), (0, None, None, None))

    def test_the_provider_count_is_the_last_one_it_said(self):
        rows = [
            row('1', at=NOW - timedelta(hours=2), remaining_requests=70),
            row('2', at=NOW - timedelta(hours=1), remaining_requests=61),
            row('3', at=NOW, outcome='timeout'),
        ]
        # 14:00 UTC son las 9:00 en Colombia.
        self.assertEqual(provider_count(rows), {'remaining_requests': 61, 'at': '2026-12-23T09:00:00-05:00'})
        self.assertIsNone(provider_count([row('3')]))

    @override_settings(LLM_BASE_URL='https://llm.invalid/v1', LLM_API_KEY='clave-falsa')
    def test_its_state_and_quota_now(self):
        model = deployment('a', requests_per_minute=10, requests_per_day=2, tokens_per_day=9_000)
        calls = [call(ago=7_200, input_tokens=1_000), call(ago=20, input_tokens=1_000, output_tokens=200)]
        panel = deployment_panel(model, calls, [], NOW)
        # La primera es de las 13:00 UTC: mañana a esa hora, las 8:00 en Colombia, deja sitio.
        self.assertEqual((panel['state'], panel['available_at']), ('daily_limit', '2026-12-24T08:00:00-05:00'))
        self.assertEqual(panel['quota'], {
            'requests_per_minute': {'used': 1, 'limit': 10},
            'requests_per_day': {'used': 2, 'limit': 2},
            'tokens_per_minute': {'used': 1_200, 'limit': None},
            'tokens_per_day': {'used': 2_200, 'limit': 9_000},
        })
        with self.settings(LLM_API_KEY=''):
            self.assertEqual(deployment_panel(model, calls, [], NOW)['state'], 'no_key')


class DailyTests(SimpleTestCase):

    def test_each_colombian_day_of_the_range(self):
        late = datetime(2026, 12, 23, 4, 30, tzinfo=timezone.utc)  # las 23:30 del 22 en Colombia
        rows = ROWS + [row('6', at=late, input_tokens=900, output_tokens=100)]
        days = daily(rows, date(2026, 12, 21), date(2026, 12, 23), [deployment('a'), deployment('b')])
        self.assertEqual([day['date'] for day in days], ['2026-12-21', '2026-12-22', '2026-12-23'])
        self.assertEqual(days[0], {
            'date': '2026-12-21', 'total': 0, 'answered': 0, 'by_fallback': 0, 'turned_away': 0, 'tokens': 0,
            'calls': {'a': 0, 'b': 0},
        })
        self.assertEqual((days[1]['total'], days[1]['tokens'], days[1]['calls']), (1, 1_000, {'a': 1, 'b': 0}))
        self.assertEqual((days[2]['total'], days[2]['by_fallback'], days[2]['turned_away']), (5, 2, 1))
        self.assertEqual(days[2]['calls'], {'a': 4, 'b': 3})
