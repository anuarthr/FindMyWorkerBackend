"""
Proveedores: los modelos de la pasarela, un modelo suelto (lo que miden las evaluaciones) y las
respuestas grabadas. Sin red: urlopen simulado. Los fallos de la llamada se prueban en
ai_gateway/tests/test_client.py.
"""
import json
import tempfile
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, override_settings

from ai_gateway.ledger import MemoryLedger
from ai_gateway.tests.helpers import http_error, http_response
from intake.prompts import PROMPT_VERSION
from intake.providers import (
    Completion,
    GatewayProvider,
    OpenAICompatibleProvider,
    ProviderError,
    SimulatedProvider,
    get_provider,
    load_recording,
)
from intake.schema import JSON_SCHEMA

from .helpers import ANSWER


def chat(content, usage=None):
    return {
        'model': 'openai/gpt-oss-20b',
        'choices': [{'message': {'role': 'assistant', 'content': content}}],
        'usage': usage if usage is not None else {'prompt_tokens': 900, 'completion_tokens': 120},
    }


class OpenAICompatibleProviderTests(SimpleTestCase):

    def setUp(self):
        self.provider = OpenAICompatibleProvider(
            base_url='https://llm.invalid/openai/v1/', api_key='clave-falsa',
            model='openai/gpt-oss-20b', timeout=5, reasoning_effort='low',
        )
        patcher = mock.patch('ai_gateway.client.urllib.request.urlopen')
        self.urlopen = patcher.start()
        self.addCleanup(patcher.stop)

    def assertFails(self, reason):
        with self.assertRaises(ProviderError) as caught:
            self.provider.complete('sistema', 'usuario')
        self.assertEqual(caught.exception.reason, reason)
        return caught.exception

    def test_the_request(self):
        self.urlopen.return_value = http_response(chat(json.dumps(ANSWER)))
        self.provider.complete('sistema', 'usuario')

        request = self.urlopen.call_args.args[0]
        self.assertEqual(self.urlopen.call_args.kwargs, {'timeout': 5})
        self.assertEqual(request.full_url, 'https://llm.invalid/openai/v1/chat/completions')
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(request.get_header('Authorization'), 'Bearer clave-falsa')
        self.assertEqual(request.get_header('Content-type'), 'application/json')
        body = json.loads(request.data)
        self.assertEqual(body['model'], 'openai/gpt-oss-20b')
        self.assertEqual(body['messages'], [
            {'role': 'system', 'content': 'sistema'},
            {'role': 'user', 'content': 'usuario'},
        ])
        self.assertEqual(body['response_format'], {
            'type': 'json_schema',
            'json_schema': {'name': 'service_request', 'strict': True, 'schema': JSON_SCHEMA},
        })
        self.assertEqual(body['reasoning_effort'], 'low')
        self.assertEqual((body['temperature'], body['max_completion_tokens']), (0.2, 1024))

    def test_reasoning_effort_is_only_sent_when_set(self):
        self.provider.reasoning_effort = ''
        self.urlopen.return_value = http_response(chat(json.dumps(ANSWER)))
        self.provider.complete('sistema', 'usuario')
        self.assertNotIn('reasoning_effort', json.loads(self.urlopen.call_args.args[0].data))

    def test_the_answer_and_its_tokens(self):
        self.urlopen.return_value = http_response(chat(json.dumps(ANSWER)))
        self.assertEqual(
            self.provider.complete('sistema', 'usuario'),
            Completion(data=ANSWER, model='openai/gpt-oss-20b', prompt_tokens=900, completion_tokens=120),
        )

    def test_a_failed_call(self):
        self.urlopen.side_effect = http_error(429, retry_after='7')
        self.assertEqual(self.assertFails('rate_limited').retry_after, 7)

    def test_answers_that_are_not_json(self):
        for body in (b'<html>error</html>', chat('esto no es JSON'), chat(None), {'choices': []}):
            self.urlopen.return_value = http_response(body)
            with self.subTest(body=body):
                self.assertFails('bad_response')


RECORDING = {
    'model': 'modelo-grabado',
    'prompt_version': PROMPT_VERSION,
    'items': [
        {'id': 'a', 'sent': 'mensaje grabado', 'data': ANSWER, 'prompt_tokens': 10, 'completion_tokens': 5},
        {'id': 'b', 'sent': 'mensaje que falló', 'error': 'timeout'},
    ],
}


class SimulatedProviderTests(SimpleTestCase):

    def test_replays_what_was_recorded(self):
        provider = SimulatedProvider(RECORDING)
        self.assertEqual(
            provider.complete('sistema', 'mensaje grabado'),
            Completion(data=ANSWER, model='modelo-grabado', prompt_tokens=10, completion_tokens=5),
        )
        with self.assertRaises(ProviderError) as failed:
            provider.complete('sistema', 'mensaje que falló')
        self.assertEqual(failed.exception.reason, 'timeout')
        with self.assertRaises(ProviderError) as unknown:
            provider.complete('sistema', 'otro mensaje')
        self.assertEqual(unknown.exception.reason, 'not_recorded')

    def test_answers_to_another_prompt_are_not_loaded(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch('intake.providers.RECORDINGS_DIR', Path(folder)):
            load_recording.cache_clear()
            self.addCleanup(load_recording.cache_clear)
            (Path(folder) / 'modelo-grabado.json').write_text(
                json.dumps({**RECORDING, 'prompt_version': 'v0'}), encoding='utf-8',
            )
            self.assertEqual(load_recording('modelo-grabado'), {'model': 'modelo-grabado'})
            load_recording.cache_clear()
            (Path(folder) / 'modelo-grabado.json').write_text(json.dumps(RECORDING), encoding='utf-8')
            self.assertEqual(SimulatedProvider.for_model('modelo-grabado').answers.keys(),
                             {'mensaje grabado', 'mensaje que falló'})


@override_settings(
    LLM_PROVIDER='openai', LLM_BASE_URL='https://api.groq.com/openai/v1', LLM_MODEL='openai/gpt-oss-20b',
    LLM_API_KEY='clave-falsa', LLM_FALLBACKS=['groq:gpt-oss-120b'],
)
class GatewayProviderTests(SimpleTestCase):

    def setUp(self):
        for target, name in (('ai_gateway.client.urllib.request.urlopen', 'urlopen'), ('ai_gateway.gateway.DatabaseLedger', 'ledger')):
            patcher = mock.patch(target)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        self.ledger.return_value = MemoryLedger()
        self.provider, _ = get_provider()

    def test_the_request_is_the_same_the_evaluation_measures(self):
        self.urlopen.return_value = http_response(chat(json.dumps(ANSWER)))
        self.provider.complete('sistema', 'usuario')
        measured = OpenAICompatibleProvider(
            'https://api.groq.com/openai/v1', 'clave-falsa', 'openai/gpt-oss-20b', 5, reasoning_effort='low',
        )
        self.assertEqual(json.loads(self.urlopen.call_args.args[0].data), measured.body('sistema', 'usuario'))

    def test_an_answer_outside_the_schema_goes_to_the_next_model(self):
        self.urlopen.side_effect = [
            http_response(chat(json.dumps({**ANSWER, 'profession': 'ASTRONAUT'}))),
            http_response({**chat(json.dumps(ANSWER)), 'model': 'openai/gpt-oss-120b'}),
        ]
        with self.assertLogs('ai_gateway.gateway', 'WARNING'):
            completion = self.provider.complete('sistema', 'usuario')
        self.assertEqual(completion, Completion(
            data=ANSWER, model='openai/gpt-oss-120b', prompt_tokens=900, completion_tokens=120, provider='groq',
        ))

    def test_when_no_model_answers(self):
        self.urlopen.side_effect = [http_error(503), TimeoutError()]
        with self.assertLogs('ai_gateway.gateway', 'WARNING'), self.assertRaises(ProviderError) as caught:
            self.provider.complete('sistema', 'usuario')
        self.assertEqual(caught.exception.reason, 'timeout')


class GetProviderTests(SimpleTestCase):

    @override_settings(LLM_PROVIDER='openai', LLM_API_KEY='')
    def test_openai_without_a_key(self):
        self.assertEqual(get_provider(), (None, 'no_key'))

    @override_settings(LLM_PROVIDER='off')
    def test_off(self):
        self.assertEqual(get_provider(), (None, 'disabled'))

    @override_settings(LLM_PROVIDER='openai', LLM_API_KEY='clave-falsa', LLM_BASE_URL='https://llm.invalid/v1', LLM_MODEL='un-modelo')
    def test_openai_with_a_key(self):
        provider, reason = get_provider()
        self.assertEqual(reason, '')
        self.assertIsInstance(provider, GatewayProvider)
        self.assertEqual([deployment.model for deployment in provider.route.deployments], ['un-modelo'])

    @override_settings(LLM_PROVIDER='simulated', LLM_MODEL='modelo-sin-grabar')
    def test_simulated(self):
        provider, reason = get_provider()
        self.assertEqual(reason, '')
        self.assertIsInstance(provider, SimulatedProvider)
        self.assertEqual(provider.answers, {})
