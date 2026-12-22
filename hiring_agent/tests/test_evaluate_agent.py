"""The command that measures: what it keeps when the quota runs out, with the rules in the place of the provider."""
import json
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings

from hiring_agent.deciders import RulesModel
from intake.providers import ProviderError

COMMAND = 'hiring_agent.management.commands.evaluate_agent'


class LimitedModel(RulesModel):
    """The rules until `calls` run out; then, the daily limit of the provider."""

    def __init__(self, calls):
        self.calls = calls

    def reply(self, messages, tools):
        if not self.calls:
            raise ProviderError('rate_limited', retry_after=840)
        self.calls -= 1
        return super().reply(messages, tools)


@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='clave-falsa', LLM_MODEL='un-modelo')
class EvaluateAgentTests(SimpleTestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'dev.json'
        # If the limit stopped working, the test has to fail and not to wait for 14 minutes.
        patcher = mock.patch('hiring_agent.eval.runner.time.sleep')
        patcher.start()
        self.addCleanup(patcher.stop)

    def measure(self, calls, *arguments):
        self.model, self.said = LimitedModel(calls), StringIO()
        with mock.patch(f'{COMMAND}.ToolCallingModel', return_value=self.model):
            call_command(
                'evaluate_agent', '--mode=model', '--split=dev', '--pause=0', f'--json={self.path}', *arguments,
                stdout=StringIO(), stderr=self.said,
            )

    def saved(self):
        return [result['id'] for result in json.loads(self.path.read_text(encoding='utf-8'))['results']]

    def test_the_daily_limit_stops_the_run_and_resume_goes_on(self):
        # Two calls for each of the first three scenarios, and one that is lost with the fourth.
        with self.assertRaisesMessage(CommandError, 'wait 14 minutes: it looks like its daily limit. 3 of 16'):
            self.measure(7)
        self.assertEqual(self.saved(), ['d01', 'd02', 'd03'])
        self.assertEqual(self.said.getvalue().splitlines()[0], 'd01: completo')

        self.measure(1000, '--resume')
        self.assertEqual(self.saved(), [f'd{number:02}' for number in range(1, 17)])
        self.assertNotIn('d03', self.said.getvalue())

    def test_the_file_is_there_before_the_first_call(self):
        """With the limit already reached --resume works too, and a wrong folder is noticed without spending."""
        with self.assertRaisesMessage(CommandError, '0 of 16 scenarios are done'):
            self.measure(0)
        self.measure(1000, '--resume')
        self.assertEqual(len(self.saved()), 16)

        self.path = self.path.parent / 'no-existe' / 'dev.json'
        with self.assertRaises(FileNotFoundError):
            self.measure(1000)
        self.assertEqual(self.model.calls, 1000)

    def test_a_file_that_cost_quota_is_not_overwritten(self):
        self.path.write_text('{"model": "otro", "prompt": "a1", "split": "dev", "results": []}', encoding='utf-8')
        for arguments, reason in (((), 'already exists'), (('--resume',), 'is not a run with this model')):
            with self.subTest(arguments=arguments), self.assertRaisesMessage(CommandError, reason):
                self.measure(1000, *arguments)
            self.assertEqual(self.model.calls, 1000)

    def test_resume_needs_the_file(self):
        with self.assertRaisesMessage(CommandError, '--resume needs --json'):
            self.measure(1000, '--resume')
