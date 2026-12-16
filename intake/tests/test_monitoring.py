"""
Las cifras del panel de calidad de la IA (intake/monitoring.py), sin base de datos.

Cada cifra se compara con la cuenta hecha a mano sobre las filas de abajo; la
cuenta va en el comentario de cada prueba. Si cambia cómo se calcula una cifra,
su prueba falla.
"""
from datetime import date, datetime, timezone as dt_timezone

from django.test import SimpleTestCase

from intake.monitoring import (
    by_prompt_version,
    daily,
    is_model_call,
    percentile,
    summarize,
)


def utc(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=dt_timezone.utc)


def row(created_at, source, **fields):
    defaults = {
        'fallback_reason': '', 'provider': 'openai', 'prompt_version': 'v2', 'latency_ms': 0.0,
        'prompt_tokens': 0, 'completion_tokens': 0, 'redactions': 0, 'blocked_sentences': 0,
    }
    return {'created_at': created_at, 'source': source, **defaults, **fields}


# Hora de Colombia = UTC - 5. Entre paréntesis, el día y la hora en Colombia.
ROWS = [
    # 1 (9 dic, 09:00)
    row(utc(9, 14), 'model', latency_ms=1200.0, prompt_tokens=1100, completion_tokens=150, redactions=1),
    # 2 (9 dic, 23:30): en UTC ya es 10 dic; cuenta para el 9
    row(utc(10, 4, 30), 'model', latency_ms=1800.0, prompt_tokens=1200, completion_tokens=170),
    # 3 (10 dic, 00:30)
    row(utc(10, 5, 30), 'model', latency_ms=900.0, prompt_tokens=1000, completion_tokens=130, redactions=2),
    # 4 (10 dic, 11:00)
    row(utc(10, 16), 'cache', latency_ms=5.0),
    # 5 (10 dic, 12:00)
    row(utc(10, 17), 'rules', fallback_reason='timeout', latency_ms=12000.0),
    # 6 (10 dic, 13:00): respuesta fuera del esquema, gastó sus tokens
    row(utc(10, 18), 'rules', fallback_reason='invalid_output', latency_ms=2500.0,
        prompt_tokens=1150, completion_tokens=1024),
    # 7 (10 dic, 14:00): sin cupo ese día, no se preguntó al modelo
    row(utc(10, 19), 'rules', fallback_reason='daily_limit', latency_ms=3.0),
    # 8 (8 dic, 10:00): proveedor simulado, sin grabación para el texto
    row(utc(8, 15), 'rules', fallback_reason='not_recorded', provider='simulated', prompt_version='v1',
        latency_ms=4.0),
    # 9 (10 dic, 15:00): solo órdenes al asistente
    row(utc(10, 20), 'guard', provider='', latency_ms=1.0, blocked_sentences=2),
    # 10 (8 dic, 11:00): respuesta grabada; sus tokens no son de hoy
    row(utc(8, 16), 'model', provider='simulated', prompt_version='v1', latency_ms=2.0,
        prompt_tokens=1059, completion_tokens=140, redactions=1, blocked_sentences=1),
    # 11 (10 dic, 16:00)
    row(utc(10, 21), 'rules', fallback_reason='timeout', latency_ms=12000.0),
]


class PercentileTests(SimpleTestCase):
    """Rango más cercano: el valor en la posición techo(95 % de n), contando desde 1."""

    def test_nearest_rank(self):
        # n = 20: techo(19) = 19.º valor. Interpolando saldría 19,05.
        self.assertEqual(percentile(list(range(1, 21)), 95), 19)
        # n = 21: techo(19,95) = 20.º valor.
        self.assertEqual(percentile(list(range(21, 0, -1)), 95), 20)
        # n = 4: techo(3,8) = 4.º, el mayor.
        self.assertEqual(percentile([900.0, 1800.0, 1200.0, 2.0], 95), 1800.0)
        self.assertEqual(percentile([7.0], 95), 7.0)
        self.assertEqual(percentile([3.0, 1.0], 50), 1.0)

    def test_without_values(self):
        self.assertIsNone(percentile([], 95))


class SummaryTests(SimpleTestCase):

    def setUp(self):
        self.summary = summarize(ROWS)

    def test_calls_by_source(self):
        # model: filas 1, 2, 3 y 10; cache: 4; rules: 5, 6, 7, 8 y 11; guard: 9. Total 11.
        self.assertEqual(self.summary['calls'], 11)
        self.assertEqual(self.summary['by_source'], {
            'model': {'count': 4, 'share': 0.3636},  # 4/11 = 0,363636...
            'cache': {'count': 1, 'share': 0.0909},  # 1/11 = 0,090909...
            'rules': {'count': 5, 'share': 0.4545},  # 5/11 = 0,454545...
            'guard': {'count': 1, 'share': 0.0909},
        })

    def test_fallback_reasons(self):
        # timeout dos veces (2/11 = 0,1818); las demás una vez, por orden alfabético.
        self.assertEqual(self.summary['fallback_reasons'], [
            {'reason': 'timeout', 'count': 2, 'share': 0.1818},
            {'reason': 'daily_limit', 'count': 1, 'share': 0.0909},
            {'reason': 'invalid_output', 'count': 1, 'share': 0.0909},
            {'reason': 'not_recorded', 'count': 1, 'share': 0.0909},
        ])

    def test_latency_overall(self):
        # 1200 + 1800 + 900 + 5 + 12000 + 2500 + 3 + 4 + 1 + 2 + 12000 = 30415; 30415 / 11 = 2765.
        # p95: techo(0,95 × 11) = techo(10,45) = 11.º valor de 11, el mayor: 12000.
        self.assertEqual(self.summary['latency_ms']['all'], {'calls': 11, 'mean': 2765.0, 'p95': 12000.0})

    def test_latency_by_source(self):
        latency = self.summary['latency_ms']
        # model: 1200, 1800, 900 y 2. Media 3902 / 4 = 975,5; p95: techo(3,8) = 4.º = 1800.
        self.assertEqual(latency['model'], {'calls': 4, 'mean': 975.5, 'p95': 1800.0})
        self.assertEqual(latency['cache'], {'calls': 1, 'mean': 5.0, 'p95': 5.0})
        # rules: 12000, 2500, 3, 4 y 12000. Media 26507 / 5 = 5301,4; p95: techo(4,75) = 5.º = 12000.
        self.assertEqual(latency['rules'], {'calls': 5, 'mean': 5301.4, 'p95': 12000.0})
        self.assertEqual(latency['guard'], {'calls': 1, 'mean': 1.0, 'p95': 1.0})

    def test_privacy(self):
        # Datos tapados: 1 (fila 1) + 2 (fila 3) + 1 (fila 10) = 4, en 3 llamadas (3/11 = 0,2727).
        # Frases quitadas: 2 (fila 9) + 1 (fila 10) = 3, en 2 llamadas (2/11 = 0,1818).
        self.assertEqual(self.summary['privacy'], {
            'redactions': 4,
            'calls_with_redactions': 3,
            'calls_with_redactions_share': 0.2727,
            'blocked_sentences': 3,
            'calls_with_blocked_sentences': 2,
            'calls_with_blocked_sentences_share': 0.1818,
        })

    def test_usage(self):
        # Llamadas al modelo: 1, 2 y 3 (contestó), 5 y 11 (timeout) y 6 (fuera del esquema) = 6.
        # No cuentan la 4 (caché), la 7 (sin cupo), la 9 (filtro) ni las simuladas 8 y 10.
        # Tokens sin las simuladas: entrada 1100 + 1200 + 1000 + 1150 = 4450; salida 150 + 170 + 130 + 1024 = 1474.
        # Por respuesta del modelo (filas 1, 2 y 3): entrada 3300 / 3 = 1100; salida 450 / 3 = 150.
        self.assertEqual(self.summary['usage'], {
            'model_calls': 6,
            'turned_away': 1,
            'prompt_tokens': 4450,
            'completion_tokens': 1474,
            'total_tokens': 5924,
            'per_answer': {'answers': 3, 'prompt': 1100.0, 'completion': 150.0, 'total': 1250.0},
        })

    def test_which_calls_took_a_slot(self):
        self.assertEqual([index for index, item in enumerate(ROWS, 1) if is_model_call(item)], [1, 2, 3, 5, 6, 11])

    def test_without_rows(self):
        summary = summarize([])
        self.assertEqual(summary['calls'], 0)
        self.assertEqual(summary['by_source']['model'], {'count': 0, 'share': None})
        self.assertEqual(summary['fallback_reasons'], [])
        self.assertIsNone(summary['latency_ms']['all'])
        self.assertIsNone(summary['usage']['per_answer'])
        self.assertIsNone(summary['privacy']['calls_with_redactions_share'])


class DailyTests(SimpleTestCase):
    """Del 8 al 11 de diciembre, con un tope de 2 llamadas y una cuota de 3000 tokens al día."""

    def setUp(self):
        self.daily = daily(ROWS, date(2026, 12, 8), date(2026, 12, 11), call_limit=2, token_quota=3000)

    def test_every_day_of_the_range_by_colombian_date(self):
        self.assertEqual(self.daily['days'], [
            # 8 dic: solo las simuladas, que no gastan cuota.
            {'date': '2026-12-08', 'model_calls': 0, 'turned_away': 0,
             'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0},
            # 9 dic: filas 1 y 2 (la 2 es del 10 en UTC). 1100 + 1200 = 2300; 150 + 170 = 320.
            {'date': '2026-12-09', 'model_calls': 2, 'turned_away': 0,
             'prompt_tokens': 2300, 'completion_tokens': 320, 'total_tokens': 2620},
            # 10 dic: llamadas 3, 5, 6 y 11; la 7 se quedó sin cupo. 1000 + 1150 = 2150; 130 + 1024 = 1154.
            {'date': '2026-12-10', 'model_calls': 4, 'turned_away': 1,
             'prompt_tokens': 2150, 'completion_tokens': 1154, 'total_tokens': 3304},
            # 11 dic: sin llamadas, pero el día sale.
            {'date': '2026-12-11', 'model_calls': 0, 'turned_away': 0,
             'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0},
        ])

    def test_against_the_limits(self):
        self.assertEqual(self.daily['limits'], {'model_calls': 2, 'tokens': 3000})
        self.assertEqual(self.daily['peak_model_calls'], {'date': '2026-12-10', 'value': 4})
        self.assertEqual(self.daily['peak_tokens'], {'date': '2026-12-10', 'value': 3304})
        # Solo el 10: 4 llamadas > 2 y 3304 tokens > 3000. El 9 llega justo a 2 llamadas: no pasa.
        self.assertEqual(self.daily['days_over_call_limit'], 1)
        self.assertEqual(self.daily['days_over_token_quota'], 1)
        self.assertEqual(self.daily['days_with_turned_away'], 1)

    def test_a_tie_shows_the_first_day(self):
        result = daily([], date(2026, 12, 8), date(2026, 12, 9), call_limit=2, token_quota=3000)
        self.assertEqual(result['peak_model_calls'], {'date': '2026-12-08', 'value': 0})
        self.assertEqual(len(result['days']), 2)

    def test_rows_outside_the_range_are_left_out(self):
        # Solo el 9: filas 1 y 2.
        result = daily(ROWS, date(2026, 12, 9), date(2026, 12, 9), call_limit=2, token_quota=3000)
        self.assertEqual([entry['model_calls'] for entry in result['days']], [2])


class PromptVersionTests(SimpleTestCase):

    def test_each_version_in_the_order_it_started(self):
        v1, v2 = by_prompt_version(ROWS)

        # v1: filas 8 y 10, ambas del simulado. Ninguna respuesta gastó cuota.
        self.assertEqual(v1['version'], 'v1')
        self.assertEqual(v1['calls'], 2)
        self.assertEqual((v1['first_at'], v1['last_at']), ('2026-12-08T10:00:00-05:00', '2026-12-08T11:00:00-05:00'))
        self.assertEqual(v1['by_source']['model'], {'count': 1, 'share': 0.5})
        self.assertEqual(v1['by_source']['rules'], {'count': 1, 'share': 0.5})
        self.assertEqual(v1['model_latency_ms'], {'calls': 1, 'mean': 2.0, 'p95': 2.0})
        self.assertIsNone(v1['tokens_per_answer'])

        # v2: las otras 9. Modelo 3/9 = 0,3333; caché 1/9 = 0,1111; reglas 4/9 = 0,4444; filtro 1/9.
        self.assertEqual(v2['version'], 'v2')
        self.assertEqual(v2['calls'], 9)
        self.assertEqual((v2['first_at'], v2['last_at']), ('2026-12-09T09:00:00-05:00', '2026-12-10T16:00:00-05:00'))
        self.assertEqual(v2['by_source'], {
            'model': {'count': 3, 'share': 0.3333},
            'cache': {'count': 1, 'share': 0.1111},
            'rules': {'count': 4, 'share': 0.4444},
            'guard': {'count': 1, 'share': 0.1111},
        })
        # 1200, 1800 y 900: media 3900 / 3 = 1300; p95: techo(2,85) = 3.º = 1800.
        self.assertEqual(v2['model_latency_ms'], {'calls': 3, 'mean': 1300.0, 'p95': 1800.0})
        self.assertEqual(v2['tokens_per_answer'], {'answers': 3, 'prompt': 1100.0, 'completion': 150.0, 'total': 1250.0})
