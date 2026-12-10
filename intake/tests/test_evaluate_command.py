"""El comando evaluate_intake y el proveedor paciente de la evaluación, sin red."""
import json
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings

from intake.eval.dataset import load_descriptions
from intake.eval.runner import PatientProvider, run
from intake.prompts import PROMPT_VERSION
from intake.providers import Completion, OpenAICompatibleProvider, ProviderError, load_recording

from .helpers import ANSWER, FakeProvider


class PatientProviderTests(SimpleTestCase):

    def test_waits_out_rate_limits_and_keeps_the_answer(self):
        sleeps = []
        provider = PatientProvider(
            FakeProvider(ProviderError('rate_limited', retry_after=7), ANSWER), pause=0, sleep=sleeps.append,
        )
        self.assertEqual(provider.complete('sistema', 'mensaje').data, ANSWER)
        self.assertEqual((sleeps, provider.retries), ([7], 1))
        self.assertEqual(provider.answers['mensaje'], {'data': ANSWER, 'prompt_tokens': 900, 'completion_tokens': 100})
        self.assertFalse(provider.counts_against_budget)

    def test_gives_up_after_the_last_retry(self):
        inner = FakeProvider(ProviderError('rate_limited'))
        provider = PatientProvider(inner, pause=0, max_retries=2, sleep=lambda seconds: None)
        with self.assertRaises(ProviderError):
            provider.complete('sistema', 'mensaje')
        self.assertEqual(len(inner.calls), 3)
        self.assertEqual(provider.answers['mensaje'], {'error': 'rate_limited'})

    def test_other_errors_are_not_retried(self):
        inner = FakeProvider(ProviderError('timeout'))
        provider = PatientProvider(inner, pause=0, sleep=lambda seconds: None)
        with self.assertRaises(ProviderError):
            provider.complete('sistema', 'mensaje')
        self.assertEqual(len(inner.calls), 1)

    def test_paces_the_calls(self):
        now, sleeps = [0.0], []
        provider = PatientProvider(FakeProvider(), pause=2.5, sleep=sleeps.append, clock=lambda: now[0])
        provider.wait_turn()
        provider.complete('sistema', 'uno')
        now[0] = 0.5
        provider.wait_turn()
        provider.complete('sistema', 'dos')
        self.assertEqual(sleeps, [2.0])

    def test_the_waits_are_not_latency(self):
        # Real sleeps: the pause and the 429 wait happen, but the latency does not count them.
        item = load_descriptions()[0]
        provider = PatientProvider(
            FakeProvider(ProviderError('rate_limited', retry_after=0.3), ANSWER, ANSWER), pause=0.3,
        )
        results = run([item, item], provider)
        self.assertEqual(provider.retries, 1)
        for result in results.values():
            self.assertEqual(result.source, 'model')
            self.assertLess(result.latency_ms, 150)


class EvaluateIntakeCommandTests(SimpleTestCase):

    def call(self, *args):
        out = StringIO()
        call_command('evaluate_intake', *args, stdout=out, stderr=StringIO())
        return out.getvalue()

    def test_the_rules(self):
        dev = sum(item.split == 'dev' for item in load_descriptions())
        output = self.call('--mode', 'rules', '--split', 'dev')
        self.assertIn('reglas', output)
        self.assertIn(f'| dev | {dev} |', output)
        self.assertNotIn('| test |', output)

    @override_settings(LLM_API_KEY='')
    def test_the_live_model_needs_a_key(self):
        with self.assertRaisesMessage(CommandError, 'LLM_API_KEY'):
            self.call('--mode', 'model')

    def test_record_only_with_the_live_model(self):
        with self.assertRaisesMessage(CommandError, '--record'):
            self.call('--mode', 'rules', '--record')

    def test_recorded_mode_needs_a_recording(self):
        with self.assertRaisesMessage(CommandError, 'no recorded answers'):
            self.call('--mode', 'recorded', '--model', 'modelo/sin-grabar')

    @override_settings(LLM_API_KEY='clave-falsa', LLM_BASE_URL='https://llm.invalid/v1')
    def test_records_the_live_answers_and_replays_them(self):
        answer = Completion(data=ANSWER, model='modelo/prueba', prompt_tokens=900, completion_tokens=100)
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch('intake.providers.RECORDINGS_DIR', Path(folder)), \
                mock.patch.object(OpenAICompatibleProvider, 'complete', return_value=answer) as complete:
            load_recording.cache_clear()
            self.addCleanup(load_recording.cache_clear)
            self.call('--mode', 'model', '--model', 'modelo/prueba', '--split', 'dev', '--pause', '0', '--record')

            dev = [item.id for item in load_descriptions() if item.split == 'dev']
            self.assertEqual(complete.call_count, len(dev))
            recording = json.loads((Path(folder) / 'modelo__prueba.json').read_text(encoding='utf-8'))
            self.assertEqual((recording['model'], recording['prompt_version']), ('modelo/prueba', PROMPT_VERSION))
            self.assertEqual(recording['settings']['host'], 'llm.invalid')
            self.assertNotIn('clave-falsa', json.dumps(recording))
            self.assertEqual([entry['id'] for entry in recording['items']], dev)
            self.assertTrue(all(entry['sent'].startswith('<descripcion>') for entry in recording['items']))

            replay = self.call('--mode', 'recorded', '--model', 'modelo/prueba', '--split', 'dev')
            self.assertIn('respuestas grabadas', replay)
            # The fake answered PLUMBER to everything: only the plumbing descriptions are right.
            self.assertEqual(complete.call_count, len(dev))
