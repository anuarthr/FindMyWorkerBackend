"""
Qué recibe la web cuando otro modelo revisa la respuesta, y qué se gasta. Los dos modelos y la
búsqueda son de mentira: esas partes tienen sus pruebas.
"""
import json
from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.db.models import F
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from ai_gateway.client import ProviderError, Reply
from ai_gateway.models import ModelCall
from ai_gateway.routes import KNOWLEDGE_REVIEW_MODEL
from ai_traces import attributes as names
from ai_traces.models import Trace
from knowledge.answers import REVIEW_WAIT_SECONDS, WAIT_SECONDS, answer
from knowledge.models import Passage
from knowledge.retrieval import Retrieval
from users.models import User

URL = '/api/knowledge/answer/'
QUESTION = '¿Qué garantía tiene una reparación?'
TEXT = 'Tiene garantía de tres (3) meses, salvo que aceptes por escrito que no la tenga.'
FOUND = [Passage(key='ley#1', kind='ley', title='Artículo 8', text=TEXT, url='https://ejemplo.test', read_on='2026-12-23')]
WRITER, REVIEWER = 'openai/gpt-oss-120b', 'openai/gpt-oss-20b'


def reply(content):
    return Reply({'choices': [{'message': {'content': json.dumps(content)}}], 'usage': {'prompt_tokens': 900, 'completion_tokens': 90}})


def written(text='Tiene garantía de tres (3) meses.'):
    return reply({'answerable': True, 'sentences': [{'text': text, 'passages': ['P1']}]})


def reviewed(support, evidence='Tiene garantía de tres (3) meses'):
    return reply({'sentences': [{
        'sentence': 'F1', 'evidence': [evidence], 'conditions': ['salvo que aceptes por escrito'],
        'omitted': ['salvo que aceptes por escrito'], 'problem': 'calla la excepción', 'support': support,
    }]})


@override_settings(
    KNOWLEDGE_ANSWERS=True, KNOWLEDGE_REVIEW=True, KNOWLEDGE_DAILY_REQUEST_LIMIT=40, LLM_API_KEY='clave-de-prueba',
    LLM_BASE_URL='https://api.groq.com/openai/v1', LLM_MODEL=REVIEWER, LLM_FALLBACKS=[], LLM_DAILY_REQUEST_LIMIT=90,
)
class ReviewedAnswerTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(email='revision@test.com', password='Clave12345!', role='CLIENT')

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.answers = {WRITER: written(), REVIEWER: reviewed('yes')}
        self.asked = []
        for target, double in (
            ('ai_gateway.gateway.post_chat', self.post_chat),
            ('knowledge.answers.retrieve', lambda question, any_score: Retrieval(answered=True, passages=list(FOUND))),
        ):
            patcher = patch(target, double)
            patcher.start()
            self.addCleanup(patcher.stop)

    def post_chat(self, base_url, api_key, body, timeout):
        self.asked.append(body['model'])
        found = self.answers[body['model']]
        if isinstance(found, Exception):
            raise found
        return found

    def ask(self):
        """Pregunta sin llamadas anteriores: ni el minuto ni el descanso tras un fallo cuentan aquí"""
        ModelCall.objects.all().delete()
        self.asked.clear()
        response = self.client.post(URL, {'question': QUESTION}, format='json')
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_an_answer_that_passes(self):
        body = self.ask()
        self.assertEqual((body['status'], body['review'], len(body['sentences'])), ('written', 'passed', 1))
        self.assertEqual(self.asked, [WRITER, REVIEWER])
        self.assertEqual(
            list(ModelCall.objects.order_by('started_at').values_list('route', 'outcome')),
            [('knowledge', 'ok'), ('knowledge_review', 'ok')],
        )
        self.assertEqual((self.ask()['status'], self.asked), ('written', []))  # asked again, nobody reads it again

    def test_one_that_does_not_is_not_shown(self):
        for support, evidence in (('partly', 'garantía de tres (3) meses'), ('no', ''), ('yes', 'palabras que no están')):
            with self.subTest(support=support):
                cache.clear()
                self.answers[REVIEWER] = reviewed(support, evidence)
                body = self.ask()
                self.assertEqual((body['status'], body['review'], len(body['passages'])), ('unavailable', 'failed', 1))
                self.assertNotIn('sentences', body)
                self.assertIn('al revisarla', body['notice'])
                self.assertNotIn('calla la excepción', json.dumps(body, ensure_ascii=False))
        # Asked again, it is written again: another answer can be right.
        self.answers |= {WRITER: written('Tres (3) meses, si no aceptaste por escrito que no la tuviera.'), REVIEWER: reviewed('yes')}
        self.assertEqual((self.ask()['status'], self.asked), ('written', [WRITER, REVIEWER]))

    def test_its_notice_comes_in_the_language_of_the_request(self):
        """Las dos partes: unidas con un «+» saldrían siempre en español"""
        self.answers[REVIEWER] = reviewed('no', '')
        self.client.credentials(HTTP_ACCEPT_LANGUAGE='en')
        notice = self.ask()['notice']
        self.assertTrue(notice.startswith('I wrote an answer, but when it was reviewed'), notice)
        self.assertTrue(notice.endswith('not legal advice.'), notice)

    def test_without_a_reviewer_nothing_is_shown(self):
        """No se enseña sin revisar; y lo redactado no se vuelve a pagar cuando el revisor ya puede"""
        self.answers[REVIEWER] = ProviderError('timeout')
        result = answer(QUESTION)
        self.assertEqual((result.status, result.reason, len(result.passages)), ('unavailable', 'timeout', 1))
        body = self.ask()
        self.assertEqual((body['review'], 'al revisarla' in body['notice']), (None, False))
        self.answers[REVIEWER] = reviewed('yes')
        self.assertEqual((self.ask()['status'], self.asked), ('written', [REVIEWER]))

    def test_it_waits_a_little_for_the_minute_of_the_reviewer(self):
        pauses = []

        def sleep(seconds):
            pauses.append(seconds)
            ModelCall.objects.update(started_at=F('started_at') - timedelta(seconds=seconds))

        for seconds_ago, status, reason, waited in ((55, 'written', '', True), (30, 'unavailable', 'cooling_down', False)):
            with self.subTest(seconds_ago=seconds_ago), patch('ai_gateway.waiting.time.sleep', side_effect=sleep):
                cache.clear()
                pauses.clear()
                ModelCall.objects.create(
                    request_id='00000000-0000-0000-0000-000000000000', route='intake', attempt=1, outcome='ok',
                    deployment=KNOWLEDGE_REVIEW_MODEL, input_tokens=5_000,
                    started_at=timezone.now() - timedelta(seconds=seconds_ago),
                )
                result = answer(QUESTION)
                self.assertEqual((result.status, result.reason, bool(pauses)), (status, reason, waited))
                self.assertLessEqual(sum(pauses), REVIEW_WAIT_SECONDS)

    def test_both_models_fit_in_what_the_web_waits(self):
        self.assertLess(WAIT_SECONDS + REVIEW_WAIT_SECONDS + 2 * settings.LLM_TIMEOUT_SECONDS, 60)

    def test_nobody_reads_an_answer_that_says_nothing(self):
        self.answers[WRITER] = reply({'answerable': False, 'sentences': []})
        self.assertEqual((self.ask()['status'], self.asked), ('not_in_sources', [WRITER]))

    def test_it_can_be_switched_off(self):
        with self.settings(KNOWLEDGE_REVIEW=False):
            body = self.ask()
        self.assertEqual((body['status'], body['review'], self.asked), ('written', None, [WRITER]))

    def test_the_trace_keeps_the_verdicts_and_no_words(self):
        for support, outcome, reason in (('yes', 'written', ''), ('partly', 'unavailable', 'not_backed')):
            with self.subTest(support=support):
                cache.clear()
                self.answers[REVIEWER] = reviewed(support)
                self.ask()
                trace = Trace.objects.first()
                self.assertEqual((trace.outcome, trace.reason, trace.model_calls), (outcome, reason, 2))
                step, = [step for step in trace.spans if step['name'] == 'review']
                self.assertEqual((step['attributes'][names.VERDICTS], step['attributes'][names.SOURCE]), ([support], 'model'))
                self.assertNotIn('garantía', json.dumps(trace.spans, ensure_ascii=False))
