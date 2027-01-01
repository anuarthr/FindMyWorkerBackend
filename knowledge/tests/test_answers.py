"""
/api/knowledge/answer/ contra PostgreSQL: qué recibe la web en cada caso y qué gasta. El modelo
es de mentira: contesta lo que diga cada prueba. La revisión de otro modelo está apagada aquí:
tiene sus pruebas en test_reviewed_answers.py.
"""
import json
from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.db.models import F
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from ai_gateway.client import ProviderError, Reply
from ai_gateway.models import ModelCall
from ai_gateway.routes import KNOWLEDGE_MODEL
from knowledge.answers import answer
from knowledge.eval.answers import ANSWER_SPLITS, read_json, retrieved_file
from knowledge.loading import load_corpus
from knowledge.management.commands.evaluate_answers import retrieved_now
from knowledge.throttles import KnowledgeAnswerThrottle
from users.models import User

URL = '/api/knowledge/answer/'
GUARANTEE = '¿Cuánto dura la garantía de una reparación?'
# La búsqueda sola no llega a su mínimo (q31 de dev), y sus pasajes sí la contestan.
BELOW_THE_MINIMUM = 'si me arrepiento de la compra, ¿en cuánto me tienen que devolver la plata?'
ON = {
    'KNOWLEDGE_ANSWERS': True, 'KNOWLEDGE_REVIEW': False, 'KNOWLEDGE_DAILY_REQUEST_LIMIT': 40,
    'LLM_API_KEY': 'clave-de-prueba', 'LLM_BASE_URL': 'https://api.groq.com/openai/v1',
    'CLOUDFLARE_ACCOUNT_ID': '', 'CLOUDFLARE_API_TOKEN': '',
}


def reply(answerable=True, text='La reparación tiene garantía.', cited=('P1',)):
    sentences = [{'text': text, 'passages': list(cited)}] if answerable else []
    content = json.dumps({'answerable': answerable, 'sentences': sentences})
    return Reply({'choices': [{'message': {'content': content}}], 'usage': {'prompt_tokens': 900, 'completion_tokens': 90}})


@override_settings(**ON)
class AnswerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        load_corpus()
        cls.user = User.objects.create_user(email='pregunta@test.com', password='Clave12345!', role='CLIENT')

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        patcher = patch('ai_gateway.gateway.post_chat', return_value=reply())
        self.model = patcher.start()
        self.addCleanup(patcher.stop)

    def ask(self, question=GUARANTEE):
        response = self.client.post(URL, {'question': question}, format='json')
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_a_written_answer(self):
        body = self.ask()

        self.assertEqual(list(body), ['status', 'sentences', 'review', 'passages', 'notice'])
        self.assertEqual((body['status'], body['review']), ('written', None))
        self.assertEqual(
            body['sentences'], [{'text': 'La reparación tiene garantía.', 'passages': [body['passages'][0]['key']]}],
        )
        self.assertIn('puede equivocarse', body['notice'])
        self.assertEqual(ModelCall.objects.get().route, 'knowledge')
        # Los mismos pasajes, y con la misma forma, que da la búsqueda.
        searched = self.client.post('/api/knowledge/', {'question': GUARANTEE}, format='json').json()
        self.assertEqual(body['passages'], searched['passages'])

    def test_the_model_can_say_no(self):
        self.model.return_value = reply(answerable=False)
        body = self.ask()
        self.assertEqual(body['status'], 'not_in_sources')
        self.assertNotIn('sentences', body)
        self.assertTrue(body['passages'])

    def test_without_passages_nobody_is_asked(self):
        body = self.ask('xyzzy plugh')
        self.assertEqual((body['status'], body['passages']), ('not_in_sources', []))
        self.model.assert_not_called()

    def test_the_model_also_reads_what_the_search_would_not_show(self):
        searched = self.client.post('/api/knowledge/', {'question': BELOW_THE_MINIMUM}, format='json').json()
        self.assertEqual((searched['answered'], searched['passages']), (False, []))

        body = self.ask(BELOW_THE_MINIMUM)
        self.assertEqual((body['status'], len(body['passages'])), ('written', 5))

    def test_what_nobody_read_is_shown_only_if_the_search_answers_for_it(self):
        self.model.side_effect = ProviderError('timeout')
        self.assertTrue(self.ask()['passages'])
        body = self.ask(BELOW_THE_MINIMUM)
        self.assertEqual((body['status'], body['passages']), ('unavailable', []))
        with self.settings(KNOWLEDGE_ANSWERS=False):
            self.assertEqual(answer(BELOW_THE_MINIMUM).passages, [])

    def test_an_answer_that_fails_a_check_is_not_shown(self):
        self.model.return_value = reply(text='Tiene garantía de 77 años.')
        body = self.ask()
        self.assertEqual(body['status'], 'unavailable')
        self.assertNotIn('77', json.dumps(body['notice']))
        self.assertNotIn('sentences', body)
        self.assertTrue(body['passages'])
        self.assertEqual(ModelCall.objects.get().outcome, 'invalid_output')

    def test_a_provider_that_fails(self):
        for reason in ('timeout', 'rate_limited', 'http_error', 'bad_response'):
            with self.subTest(reason=reason):
                ModelCall.objects.all().delete()
                self.model.side_effect = ProviderError(reason)
                result = answer(GUARANTEE)
                self.assertEqual((result.status, result.reason), ('unavailable', reason))
                self.assertTrue(result.passages)

    def test_switched_off_or_without_a_key(self):
        for name, value, reason in (('KNOWLEDGE_ANSWERS', False, 'disabled'), ('LLM_API_KEY', '', 'no_key')):
            with self.subTest(name=name), self.settings(**{name: value}):
                result = answer(GUARANTEE)
                self.assertEqual((result.status, result.reason), ('unavailable', reason))
                self.assertTrue(result.passages)
        self.model.assert_not_called()

    def test_it_stops_before_the_quota_of_the_intake(self):
        """Cuenta las llamadas de todas las funciones al modelo: al llegar al tope deja de redactar"""
        ModelCall.objects.bulk_create(
            ModelCall(
                request_id='00000000-0000-0000-0000-000000000000', route='intake', attempt=1, outcome='ok',
                deployment=KNOWLEDGE_MODEL, started_at=timezone.now() - timedelta(hours=1),
            ) for _ in range(40)
        )
        result = answer(GUARANTEE)
        self.assertEqual((result.status, result.reason), ('unavailable', 'daily_limit'))
        self.model.assert_not_called()

    def full_minute(self, seconds_ago):
        """Una llamada que llenó el minuto. Devuelve lo que se espera; al esperar, la llamada envejece"""
        ModelCall.objects.create(
            request_id='00000000-0000-0000-0000-000000000000', route='knowledge', attempt=1, outcome='ok',
            deployment=KNOWLEDGE_MODEL, input_tokens=5_000, started_at=timezone.now() - timedelta(seconds=seconds_ago),
        )
        waited = []

        def sleep(seconds):
            waited.append(seconds)
            ModelCall.objects.update(started_at=F('started_at') - timedelta(seconds=seconds))

        patcher = patch('ai_gateway.waiting.time.sleep', side_effect=sleep)
        patcher.start()
        self.addCleanup(patcher.stop)
        return waited

    def test_it_waits_for_the_minute_and_nobody_is_turned_away(self):
        waited = self.full_minute(seconds_ago=45)
        self.assertEqual(answer(GUARANTEE).status, 'written')
        self.assertTrue(0 < sum(waited) <= 15, waited)
        self.assertEqual(ModelCall.objects.filter(attempt=0).count(), 0)

    def test_it_does_not_wait_longer_than_its_time(self):
        waited = self.full_minute(seconds_ago=10)
        result = answer(GUARANTEE)
        self.assertEqual((result.status, result.reason, waited), ('unavailable', 'cooling_down', []))
        self.model.assert_not_called()

    def test_a_repeated_question_does_not_wait(self):
        self.ask()
        waited = self.full_minute(seconds_ago=45)
        self.assertEqual((self.ask()['status'], waited), ('written', []))

    def test_a_repeated_question_spends_nothing(self):
        self.assertEqual(self.ask(), self.ask(f'  {GUARANTEE} '))
        self.assertEqual(self.model.call_count, 1)

    def test_a_failure_is_not_remembered(self):
        self.model.return_value = reply(text='Son 77 años.')
        self.ask()
        self.model.return_value = reply()
        self.assertEqual(self.ask()['status'], 'written')

    def test_the_personal_data_it_recognises_does_not_leave(self):
        """Solo lo que reconocen los patrones de intake/privacy.py: «421 1234» o un nombre sí salen"""
        self.ask(f'{GUARANTEE} Mi correo es ana@example.com')
        sent = json.dumps(self.model.call_args.args[2], ensure_ascii=False)
        self.assertIn('[correo]', sent)
        self.assertNotIn('ana@example.com', sent)

    def test_it_says_beforehand_if_answers_are_written(self):
        """Encendida y con clave; un cupo gastado no la apaga, porque es pasajero"""
        self.assertEqual(APIClient().get(URL).status_code, 401)
        for changes, expected in (
            ({}, True), ({'KNOWLEDGE_ANSWERS': False}, False), ({'LLM_API_KEY': ''}, False),
            ({'KNOWLEDGE_DAILY_REQUEST_LIMIT': 0}, True),
        ):
            with self.subTest(changes=changes), self.settings(**changes):
                response = self.client.get(URL)
                self.assertEqual((response.status_code, response.json()), (200, {'available': expected}))
        self.model.assert_not_called()

    def test_opening_the_page_does_not_spend_the_limit(self):
        with patch.object(KnowledgeAnswerThrottle, 'rate', '1/min'):
            for _ in range(3):
                self.assertEqual(self.client.get(URL).status_code, 200)
            self.ask()
            self.assertEqual(self.client.get(URL).status_code, 200)

    def test_it_needs_a_session_a_question_and_has_a_limit(self):
        self.assertEqual(APIClient().post(URL, {'question': GUARANTEE}, format='json').status_code, 401)
        self.assertEqual(self.client.post(URL, {'question': 'eh'}, format='json').status_code, 400)
        cache.clear()
        with patch.object(KnowledgeAnswerThrottle, 'rate', '1/min'):
            self.ask()
            self.assertEqual(self.client.post(URL, {'question': GUARANTEE}, format='json').status_code, 429)


class RetrievedTests(TestCase):
    def test_the_recorded_passages_are_the_ones_of_the_search(self):
        """Las respuestas grabadas leyeron lo que la búsqueda da hoy; si cambia, hay que grabarlas otra vez"""
        for split in ANSWER_SPLITS:
            now = retrieved_now(split)
            with self.subTest(split=split):
                self.assertEqual(
                    now, read_json(retrieved_file(split)),
                    f'Write it again with evaluate_answers --retrieved --split {split}:\n{json.dumps(now)}',
                )
