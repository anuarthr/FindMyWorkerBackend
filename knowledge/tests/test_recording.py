"""Preguntar a un modelo de verdad y grabar lo que contesta, para medirlo después (sin red ni base)."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from ai_gateway.catalog import find
from ai_gateway.client import ProviderError, Reply
from knowledge.eval import recording
from knowledge.eval.answers import read_json


@override_settings(LLM_API_KEY='clave-falsa')
class RecordingTests(SimpleTestCase):

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file, self.log = Path(folder.name) / 'grabado.json', []
        self.options = {'pause': 0, 'leave': 30, 'limit': 30}
        for name in ('time.sleep', 'post_chat'):
            patcher = patch(f'knowledge.eval.recording.{name}')
            setattr(self, name.split('.')[-1], patcher.start())
            self.addCleanup(patcher.stop)
        self.left = 99
        self.post_chat.side_effect = lambda url, key, body, timeout: Reply(
            {'choices': [{'message': {'content': body['texto']}}], 'usage': {'prompt_tokens': 7, 'completion_tokens': 3}},
            remaining_requests=self.left,
        )

    def record(self, version='v1', **options):
        self.post_chat.reset_mock()
        recording.record(
            self.file, {'version': version}, {key: {'texto': key.upper()} for key in ('a', 'b', 'c')}, find('groq:gpt-oss-20b'),
            lambda key, item: item['content'], {**self.options, **options}, self.log.append,
        )
        return self.post_chat.call_count, ''.join(read_json(self.file).get('items', {}))

    def test_it_asks_only_what_is_missing(self):
        self.assertEqual(self.record(limit=2), (2, 'ab'))
        self.assertEqual(self.record(), (1, 'abc'))
        self.assertEqual(self.record(), (0, 'abc'))
        self.assertEqual(self.record(version='v2', limit=1), (1, 'a'))  # con otras instrucciones no vale lo de antes
        self.assertNotIn('clave-falsa', self.file.read_text(encoding='utf-8'))

    def test_it_leaves_requests_for_the_app(self):
        self.left = 30
        self.assertEqual(self.record(), (1, 'a'))
        self.assertIn('30 requests are kept', ' '.join(self.log))

    def test_a_short_wait_goes_on_and_a_long_one_stops(self):
        for seconds, calls in ((5, 3), (4_000, 1)):
            with self.subTest(seconds=seconds):
                self.post_chat.side_effect = ProviderError('rate_limited', retry_after=seconds)
                self.assertEqual(self.record(), (calls, ''))

    def test_without_a_key_it_says_so(self):
        with self.settings(LLM_API_KEY=''), self.assertRaisesMessage(CommandError, 'LLM_API_KEY'):
            self.record()
