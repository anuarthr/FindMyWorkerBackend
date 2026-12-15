"""
GET /api/admin/ai-quality/ (con base de datos: necesita PostGIS).

Las cifras se comparan con la cuenta hecha a mano sobre los registros de
setUpTestData; la cuenta va en el comentario de cada prueba. El detalle de
cada cálculo se prueba sin base en test_monitoring.py.
"""
from datetime import datetime, timedelta, timezone as dt_timezone

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from intake.models import IntakeLog
from intake.prompts import PROMPT_VERSION
from users.models import RecommendationLog

URL = '/api/admin/ai-quality/'
RANGE = {'date_from': '2026-12-01', 'date_to': '2026-12-03'}
User = get_user_model()


def utc(day, hour):
    return datetime(2026, 12, day, hour, tzinfo=dt_timezone.utc)


def intake_log(created_at, source, **fields):
    defaults = {'provider': 'openai', 'model': 'openai/gpt-oss-20b', 'prompt_version': 'v2',
                'profession': 'PLUMBER', 'urgency': 'SOON'}
    log = IntakeLog.objects.create(source=source, **{**defaults, **fields})
    IntakeLog.objects.filter(pk=log.pk).update(created_at=created_at)  # auto_now_add no deja ponerla al crear


def search_log(created_at, strategy, response_time_ms, **fields):
    log = RecommendationLog.objects.create(
        query='plomero', processed_query='plomero', strategy_used=strategy, results_count=3,
        response_time_ms=response_time_ms, **fields,
    )
    RecommendationLog.objects.filter(pk=log.pk).update(created_at=created_at)


@override_settings(LLM_DAILY_REQUEST_LIMIT=2, LLM_DAILY_TOKEN_QUOTA=3000)
class AIQualityViewTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(
            email='admin@ai-quality.test', password='ClaveSegura123', role='ADMIN', is_staff=True,
        )
        cls.customer = User.objects.create_user(
            email='cliente@ai-quality.test', password='ClaveSegura123', role='CLIENT',
        )
        # El perfil de trabajador lo crea la señal post_save de un usuario WORKER.
        plumber, electrician = (
            User.objects.create_user(email=f'{name}@ai-quality.test', password='ClaveSegura123',
                                     role='WORKER').worker_profile
            for name in ('plomero', 'electricista')
        )

        # «Cuéntame qué pasa». Hora de Colombia = UTC - 5; entre paréntesis, la de Colombia.
        # A (1 dic, 10:00)
        intake_log(utc(1, 15), 'model', prompt_version='v1', latency_ms=1000.0,
                   prompt_tokens=1000, completion_tokens=100, redactions=1)
        # B (1 dic, 23:00): en UTC ya es 2 dic
        intake_log(utc(2, 4), 'model', latency_ms=3000.0, prompt_tokens=1200, completion_tokens=200)
        # C (2 dic, 10:00): sin cupo ese día
        intake_log(utc(2, 15), 'rules', fallback_reason='daily_limit', latency_ms=2.0, blocked_sentences=1)
        # D (2 dic, 11:00)
        intake_log(utc(2, 16), 'cache', latency_ms=6.0)
        # E (2 dic, 12:00)
        intake_log(utc(2, 17), 'rules', fallback_reason='timeout', latency_ms=12000.0)
        # Fuera del rango: 30 nov, 23:00 y 4 dic, 00:00.
        intake_log(utc(1, 4), 'model', latency_ms=500.0, prompt_tokens=900, completion_tokens=90)
        intake_log(utc(4, 5), 'model', latency_ms=500.0, prompt_tokens=900, completion_tokens=90)

        # Búsqueda: S1 a S4 en el rango; la quinta, el 5 dic.
        search_log(utc(1, 15), 'tfidf', 40.0, user=cls.customer,
                   worker_clicked=plumber, click_position=0, worker_hired=plumber)
        search_log(utc(2, 15), 'tfidf', 60.0, user=cls.customer, cache_hit=True,
                   worker_clicked=electrician, click_position=1)
        search_log(utc(2, 16), 'hybrid', 80.0)
        search_log(utc(3, 15), 'hybrid', 30.0, user=cls.customer)
        search_log(utc(5, 15), 'tfidf', 10.0, user=cls.customer, worker_clicked=plumber, click_position=0)

    def setUp(self):
        cache.clear()  # el límite de peticiones vive en la caché
        self.addCleanup(cache.clear)
        self.client.force_authenticate(self.admin)

    def get(self, **params):
        return self.client.get(URL, params)

    # Acceso

    def test_only_administrators(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.get(**RANGE).status_code, 401)
        self.client.force_authenticate(self.customer)
        self.assertEqual(self.get(**RANGE).status_code, 403)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.get(**RANGE).status_code, 200)

    def test_it_only_reads(self):
        before = (IntakeLog.objects.count(), RecommendationLog.objects.count())
        self.assertEqual(self.get(**RANGE).status_code, 200)
        for method in (self.client.post, self.client.put, self.client.patch, self.client.delete):
            self.assertEqual(method(URL, {}, format='json').status_code, 405)
        self.assertEqual((IntakeLog.objects.count(), RecommendationLog.objects.count()), before)

    # Rango de fechas

    def test_by_default_the_last_30_days(self):
        today = timezone.localdate()
        data = self.get().data
        self.assertEqual(data['range'], {
            'from': (today - timedelta(days=29)).isoformat(), 'to': today.isoformat(),
            'days': 30, 'timezone': 'America/Bogota',
        })
        self.assertEqual(len(data['intake']['daily']['days']), 30)

    def test_a_wrong_range_is_refused(self):
        for params in (
            {'date_from': '2026-12-03', 'date_to': '2026-12-01'},
            {'date_from': '2026-13-01'},
            {'date_from': '2025-12-01', 'date_to': '2026-12-02'},  # 367 días
        ):
            with self.subTest(params=params):
                self.assertEqual(self.get(**params).status_code, 400)
        self.assertEqual(self.get(date_from='2025-12-02', date_to='2026-12-02').status_code, 200)  # 366

    def test_a_range_without_logs(self):
        data = self.get(date_from='2026-01-01', date_to='2026-01-02').data
        self.assertEqual(data['intake']['calls'], 0)
        self.assertEqual(data['prompt_versions'], [])
        self.assertEqual(data['search']['total_queries'], 0)
        self.assertIsNone(data['search']['avg_ctr'])

    # «Cuéntame qué pasa»

    def test_intake_figures(self):
        data = self.get(**RANGE).data
        self.assertEqual(data['range']['days'], 3)
        self.assertIsNone(data['prompt_version'])
        self.assertEqual(data['current_prompt_version'], PROMPT_VERSION)
        intake = data['intake']

        # A a E: 5 llamadas. Modelo A y B (2/5), caché D (1/5), reglas C y E (2/5).
        self.assertEqual(intake['calls'], 5)
        self.assertEqual(intake['by_source'], {
            'model': {'count': 2, 'share': 0.4},
            'cache': {'count': 1, 'share': 0.2},
            'rules': {'count': 2, 'share': 0.4},
            'guard': {'count': 0, 'share': 0.0},
        })
        self.assertEqual(intake['fallback_reasons'], [
            {'reason': 'daily_limit', 'count': 1, 'share': 0.2},
            {'reason': 'timeout', 'count': 1, 'share': 0.2},
        ])
        # 1000 + 3000 + 2 + 6 + 12000 = 16008; / 5 = 3201,6. p95: techo(4,75) = 5.º = 12000.
        self.assertEqual(intake['latency_ms']['all'], {'calls': 5, 'mean': 3201.6, 'p95': 12000.0})
        # Modelo: 1000 y 3000; media 2000; p95: techo(1,9) = 2.º = 3000.
        self.assertEqual(intake['latency_ms']['model'], {'calls': 2, 'mean': 2000.0, 'p95': 3000.0})
        self.assertIsNone(intake['latency_ms']['guard'])
        self.assertEqual(intake['privacy'], {
            'redactions': 1, 'calls_with_redactions': 1, 'calls_with_redactions_share': 0.2,
            'blocked_sentences': 1, 'calls_with_blocked_sentences': 1, 'calls_with_blocked_sentences_share': 0.2,
        })
        # Llamadas al modelo: A, B y E. Tokens: 1000 + 1200 = 2200 de entrada; 100 + 200 = 300 de salida.
        self.assertEqual(intake['usage'], {
            'model_calls': 3, 'turned_away': 1,
            'prompt_tokens': 2200, 'completion_tokens': 300, 'total_tokens': 2500,
            'per_answer': {'answers': 2, 'prompt': 1100.0, 'completion': 150.0, 'total': 1250.0},
        })

    def test_intake_per_colombian_day_against_the_limits(self):
        daily = self.get(**RANGE).data['intake']['daily']
        self.assertEqual(daily['limits'], {'model_calls': 2, 'tokens': 3000})
        self.assertEqual(daily['days'], [
            # A y B (B es del 2 dic en UTC).
            {'date': '2026-12-01', 'model_calls': 2, 'turned_away': 0,
             'prompt_tokens': 2200, 'completion_tokens': 300, 'total_tokens': 2500},
            # E llamó al modelo; C se quedó sin cupo; D salió de la caché.
            {'date': '2026-12-02', 'model_calls': 1, 'turned_away': 1,
             'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0},
            {'date': '2026-12-03', 'model_calls': 0, 'turned_away': 0,
             'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0},
        ])
        self.assertEqual(daily['peak_model_calls'], {'date': '2026-12-01', 'value': 2})
        self.assertEqual(daily['peak_tokens'], {'date': '2026-12-01', 'value': 2500})
        # 2 llamadas no pasan del tope de 2; 2500 tokens no pasan de 3000.
        self.assertEqual(
            (daily['days_over_call_limit'], daily['days_over_token_quota'], daily['days_with_turned_away']),
            (0, 0, 1),
        )

    def test_one_prompt_version(self):
        data = self.get(**RANGE, prompt_version='v2').data
        self.assertEqual(data['prompt_version'], 'v2')
        intake = data['intake']
        # B a E: modelo B (1/4), caché D (1/4), reglas C y E (2/4).
        self.assertEqual(intake['calls'], 4)
        self.assertEqual(
            {source: item['count'] for source, item in intake['by_source'].items()},
            {'model': 1, 'cache': 1, 'rules': 2, 'guard': 0},
        )
        self.assertEqual(intake['by_source']['rules']['share'], 0.5)
        # Llamadas al modelo: B y E. Tokens de B: 1200 + 200.
        self.assertEqual((intake['usage']['model_calls'], intake['usage']['total_tokens']), (2, 1400))
        self.assertEqual(intake['daily']['days'][0]['model_calls'], 1)
        # La lista de versiones no depende del filtro: sirve para elegir y comparar.
        self.assertEqual([item['version'] for item in data['prompt_versions']], ['v1', 'v2'])

    def test_prompt_versions(self):
        v1, v2 = self.get(**RANGE).data['prompt_versions']
        self.assertEqual((v1['version'], v1['calls']), ('v1', 1))
        self.assertEqual((v1['first_at'], v1['last_at']), ('2026-12-01T10:00:00-05:00', '2026-12-01T10:00:00-05:00'))
        self.assertEqual(v1['tokens_per_answer'], {'answers': 1, 'prompt': 1000.0, 'completion': 100.0, 'total': 1100.0})
        self.assertEqual((v2['version'], v2['calls']), ('v2', 4))
        self.assertEqual((v2['first_at'], v2['last_at']), ('2026-12-01T23:00:00-05:00', '2026-12-02T12:00:00-05:00'))
        self.assertEqual(v2['model_latency_ms'], {'calls': 1, 'mean': 3000.0, 'p95': 3000.0})

    # Búsqueda (IA-01), con los cálculos de users/views/analytics_views.py

    def test_search_figures(self):
        search = self.get(**RANGE).data['search']
        # S1 a S4; la del 5 dic queda fuera.
        self.assertEqual(search['total_queries'], 4)
        self.assertEqual(search['unique_users'], 1)
        # (40 + 60 + 80 + 30) / 4 = 52,5. Una de cuatro salió de la caché.
        self.assertEqual(search['avg_response_time_ms'], 52.5)
        self.assertEqual(search['cache_hit_rate'], 0.25)
        self.assertEqual(search['avg_results_per_query'], 3.0)
        # Clic en S1 y S2 (2/4); contratación en S1 (1/4).
        self.assertEqual(search['avg_ctr'], 0.5)
        self.assertEqual(search['avg_conversion_rate'], 0.25)
        # Entre las búsquedas con clic: (1/1 + 1/2) / 2 = 0,75.
        self.assertEqual(search['avg_mrr'], 0.75)
        self.assertEqual(search['by_strategy'], {
            'tfidf': {'queries': 2, 'avg_ctr': 1.0, 'avg_conversion_rate': 0.5, 'avg_response_time_ms': 50.0},
            'hybrid': {'queries': 2, 'avg_ctr': 0.0, 'avg_conversion_rate': 0.0, 'avg_response_time_ms': 55.0},
        })

    def test_the_prompt_version_does_not_filter_the_search(self):
        self.assertEqual(self.get(**RANGE, prompt_version='v1').data['search']['total_queries'], 4)
