"""El contador de tokens frente a los que cobró el proveedor en las respuestas grabadas (sin red ni base)."""
from django.test import SimpleTestCase

from ai_gateway.tokens import estimate_prompt_tokens, reserved_tokens
from intake.prompts import SYSTEM_PROMPT
from intake.providers import load_recording, request_body


class EstimateTests(SimpleTestCase):

    def test_it_stays_close_to_what_the_provider_charged(self):
        for model in ('openai/gpt-oss-20b', 'openai/gpt-oss-120b'):
            items = [item for item in load_recording(model).get('items', []) if item.get('prompt_tokens')]
            self.assertGreaterEqual(len(items), 60, f'Faltan respuestas grabadas de {model} para el prompt vigente.')
            for item in items:
                estimate = estimate_prompt_tokens(request_body(SYSTEM_PROMPT, item['sent']))
                with self.subTest(model=model, item=item['id']):
                    self.assertAlmostEqual(estimate / item['prompt_tokens'], 1, delta=0.05)

    def test_the_tools_and_the_calls_to_them_count(self):
        body = {'messages': [{'role': 'user', 'content': 'x' * 38}]}
        self.assertEqual(estimate_prompt_tokens(body), 10)
        with_tools = {**body, 'tools': [{'type': 'function', 'function': {'name': 'buscar', 'description': 'y' * 380}}]}
        self.assertGreater(estimate_prompt_tokens(with_tools), 110)
        calling = {'messages': body['messages'] + [{'role': 'assistant', 'content': None, 'tool_calls': [{'arguments': 'z' * 380}]}]}
        self.assertGreater(estimate_prompt_tokens(calling), 110)

    def test_what_is_set_aside_includes_the_longest_answer(self):
        self.assertEqual(reserved_tokens({'messages': [{'content': 'x' * 38}], 'max_completion_tokens': 1_024}), 1_034)
        self.assertEqual(reserved_tokens({'messages': [{'content': 'x' * 38}]}), 10)
