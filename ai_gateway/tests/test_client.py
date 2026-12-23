"""La llamada a la API compatible con OpenAI y todas las formas en que puede fallar (sin red: urlopen simulado)."""
import http.client
import json
import urllib.error
from unittest import mock

from django.test import SimpleTestCase

from ai_gateway.client import ProviderError, message_json, post_chat, usage

from .helpers import http_error, http_response


class PostChatTests(SimpleTestCase):

    def setUp(self):
        patcher = mock.patch('ai_gateway.client.urllib.request.urlopen')
        self.urlopen = patcher.start()
        self.addCleanup(patcher.stop)

    def post(self):
        return post_chat('https://llm.invalid/v1/', 'clave-falsa', {'model': 'm', 'messages': []}, 7)

    def assertFails(self, reason, status=None):
        with self.assertRaises(ProviderError) as caught:
            self.post()
        self.assertEqual((caught.exception.reason, caught.exception.status), (reason, status))
        return caught.exception

    def test_the_request(self):
        self.urlopen.return_value = http_response({'id': 'x'})
        self.assertEqual(self.post().payload, {'id': 'x'})
        request = self.urlopen.call_args.args[0]
        self.assertEqual(self.urlopen.call_args.kwargs, {'timeout': 7})
        self.assertEqual((request.get_method(), request.full_url), ('POST', 'https://llm.invalid/v1/chat/completions'))
        self.assertEqual(request.get_header('Authorization'), 'Bearer clave-falsa')
        self.assertEqual(json.loads(request.data), {'model': 'm', 'messages': []})
        # Sin nombre propio, la protección de Groq rechaza el cliente de Python.
        self.assertEqual(request.get_header('User-agent'), 'ai-gateway/1.0')

    def test_the_requests_left_by_the_provider_count(self):
        for value, expected in (('61', 61), ('0', 0), ('muchas', None), (None, None)):
            headers = {} if value is None else {'x-ratelimit-remaining-requests': value}
            self.urlopen.return_value = http_response({}, headers)
            with self.subTest(value=value):
                self.assertEqual(self.post().remaining_requests, expected)

    def test_a_429_says_how_long_to_wait(self):
        for value, seconds in (('7', 7), ('864.2', 864), ('0.4', 1), (None, None), ('mañana', None)):
            self.urlopen.side_effect = http_error(429, value)
            with self.subTest(value=value):
                self.assertEqual(self.assertFails('rate_limited', 429).retry_after, seconds)

    def test_other_http_errors_keep_their_status(self):
        for code in (400, 401, 413, 500, 503):
            self.urlopen.side_effect = http_error(code)
            with self.subTest(code=code):
                self.assertFails('http_error', code)

    def test_timeouts_and_network_errors(self):
        for error, reason in (
            (TimeoutError(), 'timeout'),
            (urllib.error.URLError(TimeoutError()), 'timeout'),
            (urllib.error.URLError(ConnectionRefusedError()), 'unreachable'),
            (ConnectionResetError(), 'unreachable'),
            (http.client.IncompleteRead(b''), 'unreachable'),
        ):
            self.urlopen.side_effect = error
            with self.subTest(error=error):
                self.assertFails(reason)

    def test_a_body_that_is_not_json(self):
        for body in (b'<html>error</html>', b'\xff\xfe'):
            self.urlopen.return_value = http_response(body)
            with self.subTest(body=body):
                self.assertFails('bad_response')


class ReadingTests(SimpleTestCase):

    def test_the_json_inside_the_message(self):
        self.assertEqual(message_json({'choices': [{'message': {'content': '{"a": 1}'}}]}), {'a': 1})
        for payload in ({'choices': []}, {}, [], None, {'choices': [{'message': {'content': None}}]},
                        {'choices': [{'message': {'content': 'esto no es JSON'}}]}):
            with self.subTest(payload=payload), self.assertRaises(ProviderError) as caught:
                message_json(payload)
            self.assertEqual(caught.exception.reason, 'bad_response')

    def test_the_tokens(self):
        self.assertEqual(usage({'usage': {'prompt_tokens': 900, 'completion_tokens': 120}}), (900, 120))
        odd = ({'prompt_tokens': None}, {'prompt_tokens': -5}, {'prompt_tokens': 'muchos', 'completion_tokens': {}})
        for payload in ({}, {'usage': None}, {'usage': []}, [], None, *({'usage': counts} for counts in odd)):
            with self.subTest(payload=payload):
                self.assertEqual(usage(payload), (0, 0))
