"""Proveedores: la API compatible con OpenAI (sin red: urlopen simulado) y las respuestas grabadas."""
import json
import tempfile
import urllib.error
from email.message import Message
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, override_settings

from intake.prompts import PROMPT_VERSION
from intake.providers import (
    Completion,
    OpenAICompatibleProvider,
    ProviderError,
    SimulatedProvider,
    get_provider,
    load_recording,
)
from intake.schema import JSON_SCHEMA

from .helpers import ANSWER


def http_response(body):
    response = mock.MagicMock()
    response.read.return_value = body if isinstance(body, bytes) else json.dumps(body).encode('utf-8')
    response.__enter__.return_value = response
    return response


def chat(content, usage=None):
    return {
        'model': 'openai/gpt-oss-20b',
        'choices': [{'message': {'role': 'assistant', 'content': content}}],
        'usage': usage if usage is not None else {'prompt_tokens': 900, 'completion_tokens': 120},
    }


def http_error(code, retry_after=None):
    headers = Message()
    if retry_after is not None:
        headers['Retry-After'] = retry_after
    return urllib.error.HTTPError('https://llm.invalid', code, 'error', headers, None)


class OpenAICompatibleProviderTests(SimpleTestCase):

    def setUp(self):
        self.provider = OpenAICompatibleProvider(
            base_url='https://llm.invalid/openai/v1/', api_key='clave-falsa',
            model='openai/gpt-oss-20b', timeout=5, reasoning_effort='low',
        )
        patcher = mock.patch('intake.providers.urllib.request.urlopen')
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

    def test_a_rate_limit_says_how_long_to_wait(self):
        self.urlopen.side_effect = http_error(429, retry_after='7')
        self.assertEqual(self.assertFails('rate_limited').retry_after, 7)
        self.urlopen.side_effect = http_error(429)
        self.assertIsNone(self.assertFails('rate_limited').retry_after)

    def test_other_http_errors(self):
        for code in (400, 401, 500, 503):
            self.urlopen.side_effect = http_error(code)
            with self.subTest(code=code):
                self.assertFails('http_error')

    def test_timeouts_and_network_errors(self):
        for error, reason in (
            (TimeoutError(), 'timeout'),
            (urllib.error.URLError(TimeoutError()), 'timeout'),
            (urllib.error.URLError(ConnectionRefusedError()), 'unreachable'),
            (ConnectionResetError(), 'unreachable'),
        ):
            self.urlopen.side_effect = error
            with self.subTest(error=error):
                self.assertFails(reason)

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
        self.assertFalse(provider.counts_against_budget)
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


class GetProviderTests(SimpleTestCase):

    @override_settings(LLM_PROVIDER='openai', LLM_API_KEY='')
    def test_openai_without_a_key(self):
        self.assertEqual(get_provider(), (None, 'no_key'))

    @override_settings(LLM_PROVIDER='off')
    def test_off(self):
        self.assertEqual(get_provider(), (None, 'disabled'))

    @override_settings(
        LLM_PROVIDER='openai', LLM_API_KEY='clave-falsa', LLM_BASE_URL='https://llm.invalid/v1',
        LLM_MODEL='un-modelo', LLM_TIMEOUT_SECONDS=3, LLM_REASONING_EFFORT='medium',
    )
    def test_openai_with_a_key(self):
        provider, reason = get_provider()
        self.assertEqual(reason, '')
        self.assertIsInstance(provider, OpenAICompatibleProvider)
        self.assertEqual(
            (provider.url, provider.api_key, provider.model, provider.timeout, provider.reasoning_effort),
            ('https://llm.invalid/v1/chat/completions', 'clave-falsa', 'un-modelo', 3, 'medium'),
        )

    @override_settings(LLM_PROVIDER='simulated', LLM_MODEL='modelo-sin-grabar')
    def test_simulated(self):
        provider, reason = get_provider()
        self.assertEqual(reason, '')
        self.assertIsInstance(provider, SimulatedProvider)
        self.assertEqual(provider.answers, {})
