"""GET /api/admin/ai-gateway/ (con base de datos: necesita PostGIS). El detalle de cada cifra, en test_monitoring.py."""
import uuid
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from ai_gateway.models import ModelCall

URL = '/api/admin/ai-gateway/'
User = get_user_model()


@override_settings(
    LLM_BASE_URL='https://api.groq.com/openai/v1', LLM_MODEL='openai/gpt-oss-20b', LLM_API_KEY='clave-falsa',
    LLM_FALLBACKS=['groq:gpt-oss-120b'], LLM_ROUTING='priority', LLM_DAILY_REQUEST_LIMIT=1,
)
class GatewayPanelViewTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(
            email='admin@ai-gateway.test', password='ClaveSegura123', role='ADMIN', is_staff=True,
        )
        cls.customer = User.objects.create_user(
            email='cliente@ai-gateway.test', password='ClaveSegura123', role='CLIENT',
        )
        now, request = timezone.now(), uuid.uuid4()
        common = {'route': 'intake', 'provider': 'groq'}
        ModelCall.objects.create(
            **common, request_id=request, attempt=1, started_at=now - timedelta(seconds=30), deployment='groq:gpt-oss-20b',
            outcome='rate_limited', http_status=429,
        )
        ModelCall.objects.create(
            **common, request_id=request, attempt=2, started_at=now - timedelta(seconds=29), deployment='groq:gpt-oss-120b',
            outcome='ok', latency_ms=800, input_tokens=1_000, output_tokens=200, remaining_requests=99,
        )
        ModelCall.objects.create(
            route='intake', request_id=uuid.uuid4(), attempt=0, started_at=now - timedelta(days=40), outcome='daily_limit',
        )

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_only_administrators(self):
        self.assertEqual(self.client.get(URL).status_code, 401)
        self.client.force_authenticate(self.customer)
        self.assertEqual(self.client.get(URL).status_code, 403)

    def test_the_panel(self):
        self.client.force_authenticate(self.admin)
        with self.assertNumQueries(2):  # las llamadas del rango y las de las últimas 24 horas
            response = self.client.get(URL)
        self.assertEqual(response.status_code, 200)
        panel = response.data
        self.assertEqual((panel['range']['days'], len(panel['days'])), (7, 7))
        # En el orden en que las enseña la web.
        route, agent, for_the_answers, for_the_chats = panel['routes']
        self.assertEqual((for_the_answers['name'], for_the_chats['name']), ('knowledge', 'agreements'))
        self.assertEqual((route['name'], route['strategy']), ('intake', 'priority'))
        self.assertEqual(route['deployments'], ['groq:gpt-oss-20b', 'groq:gpt-oss-120b'])
        self.assertEqual(route['requests'], {
            'total': 1, 'answered': 1, 'answered_share': 1.0, 'first_try': 0, 'by_fallback': 1, 'failed': 0, 'turned_away': 0,
        })
        self.assertEqual((agent['name'], agent['deployments']), ('agent', ['groq:gpt-oss-20b']))
        self.assertEqual(agent['requests']['total'], 0)
        main, fallback = panel['deployments']
        self.assertEqual((main['id'], main['state']), ('groq:gpt-oss-20b', 'daily_limit'))
        self.assertEqual((fallback['id'], fallback['state']), ('groq:gpt-oss-120b', 'ready'))
        self.assertEqual(fallback['provider_count']['remaining_requests'], 99)
        self.assertEqual(fallback['quota']['requests_per_day'], {'used': 1, 'limit': 90})

    def test_the_days(self):
        self.client.force_authenticate(self.admin)
        panel = self.client.get(URL, {'days': 60}).data
        self.assertEqual((len(panel['days']), panel['routes'][0]['requests']['turned_away']), (60, 1))
        for days in ('0', '91', 'ayer'):
            with self.subTest(days=days):
                self.assertEqual(self.client.get(URL, {'days': days}).status_code, 400)

    def test_no_key_ever_leaves(self):
        self.client.force_authenticate(self.admin)
        self.assertNotIn('clave-falsa', self.client.get(URL).content.decode('utf-8'))
