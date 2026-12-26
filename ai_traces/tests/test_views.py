"""GET /api/admin/ai-traces/ and /api/admin/ai-traces/<id>/ (PostgreSQL)."""
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APITestCase

from ai_traces import attributes as names
from ai_traces.models import Trace
from ai_traces.spans import fail, root, span

URL = '/api/admin/ai-traces/'
User = get_user_model()


def answer(feature, source, outcome):
    with root(feature, f'invoke {feature}') as whole:
        with span('chat a', {names.OPERATION: 'chat', names.REQUEST_MODEL: 'a', names.INPUT_TOKENS: 900}) as call:
            if source == 'rules':
                fail(call, 'timeout')
        whole.set_attributes({
            names.SOURCE: source, names.OUTCOME: outcome, names.REASON: 'timeout' if source == 'rules' else '',
        })


class TracesViewTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(email='admin@trazas.test', password='ClaveSegura123', role='ADMIN', is_staff=True)
        cls.customer = User.objects.create_user(email='cliente@trazas.test', password='ClaveSegura123', role='CLIENT')
        for _ in range(10):
            answer('intake', 'model', 'request')
        answer('agent', 'rules', 'proposal')
        answer('agent', 'model', 'message')

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.client.force_authenticate(self.admin)

    def test_only_administrators(self):
        for url in (URL, f'{URL}{Trace.objects.first().pk}/'):
            with self.subTest(url=url):
                self.client.force_authenticate(None)
                self.assertEqual(self.client.get(url).status_code, 401)
                self.client.force_authenticate(self.customer)
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_it_only_reads(self):
        url = f'{URL}{Trace.objects.first().pk}/'
        for method in ('post', 'put', 'patch', 'delete'):
            with self.subTest(method=method):
                self.assertEqual(getattr(self.client, method)(url).status_code, 405)
                self.assertEqual(getattr(self.client, method)(URL).status_code, 405)

    def test_the_newest_first_and_ten_to_a_page(self):
        with self.assertNumQueries(2):  # how many there are and the page
            page = self.client.get(URL).data
        self.assertEqual((page['count'], len(page['results'])), (12, 10))
        first = page['results'][0]
        self.assertEqual(list(first), [
            'id', 'started_at', 'duration_ms', 'feature', 'source', 'outcome', 'reason', 'model_calls', 'input_tokens',
            'output_tokens',
        ])
        self.assertEqual((first['feature'], first['source'], first['outcome']), ('agent', 'model', 'message'))
        self.assertEqual(len(self.client.get(URL, {'page': 2}).data['results']), 2)

    def test_the_filters(self):
        for filters, count in (
            ({'feature': 'agent'}, 2), ({'source': 'rules'}, 1), ({'outcome': 'request'}, 10),
            ({'feature': 'agent', 'source': 'model'}, 1), ({'feature': 'otra'}, 0),
        ):
            with self.subTest(**filters):
                self.assertEqual(self.client.get(URL, filters).data['count'], count)

    def test_one_step_by_step(self):
        trace = Trace.objects.get(source='rules')
        with self.assertNumQueries(1):
            data = self.client.get(f'{URL}{trace.pk}/').data
        self.assertEqual((data['id'], data['reason'], data['model_calls']), (trace.pk, 'timeout', 1))
        self.assertEqual([finding['code'] for finding in data['findings']], ['model_failed', 'rules'])
        whole, call = data['spans']
        self.assertEqual((whole['parent'], call['parent'], call['name']), ('', whole['id'], 'chat a'))
        self.assertEqual(call['attributes'], {
            names.OPERATION: 'chat', names.REQUEST_MODEL: 'a', names.INPUT_TOKENS: 900, names.ERROR: 'timeout',
        })

    def test_one_that_is_not_there(self):
        self.assertEqual(self.client.get(f"{URL}{'0' * 32}/").status_code, 404)
