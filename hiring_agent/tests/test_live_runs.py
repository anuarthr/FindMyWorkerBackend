"""
live_runs.json: what the agent completed with a real model, that nobody can work out again.

The answers of the model were not kept, so its figures are compared with the document that tells
the runs. The ones of the rules are measured here.
"""
import json
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from core.metrics import mcnemar
from hiring_agent import eval as evaluation
from hiring_agent.deciders import RulesModel
from hiring_agent.eval.runner import run, totals


class LiveRunsTests(SimpleTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.stored = json.loads((Path(evaluation.__file__).parent / 'live_runs.json').read_text(encoding='utf-8'))
        cls.document = (Path(settings.BASE_DIR) / 'docs' / 'HIRING_AGENT.md').read_text(encoding='utf-8')
        cls.rules = {split: list(run(RulesModel(), split)) for split in ('dev', 'test')}

    def section(self, title):
        return re.search(rf'(?ms)^### {re.escape(title)}\n(.+?)(?=^##)', self.document)[1]

    def test_the_rules_complete_the_same_scenarios_today(self):
        for split, results in self.rules.items():
            with self.subTest(split=split):
                stored, found = self.stored['rules'][split], totals(results)
                self.assertEqual(stored['failed'], [result['id'] for result in results if result['failures']])
                for name in ('scenarios', 'complete', 'verdicts', 'verdicts_right'):
                    self.assertEqual(stored.get(name, 0), found[name], name)
        day = self.stored['rules']['measured_on']
        self.assertIn(f'Medido el {day} con el código', self.section('Línea base: las reglas'))

    def test_the_runs_are_the_ones_of_the_document(self):
        for split, stored in self.stored['runs'].items():
            text = self.section(stored['section'])
            name = f"`{stored['model'].split('/')[1]}`, `{stored['prompt_version']}`"
            cells = re.search(rf'(?m)^\| {name} \|(.+)\|$', text)[1]
            cells = [cell.strip() for cell in cells.split('|')]
            with self.subTest(split=split):
                self.assertIn(f"{stored['complete']} de {stored['scenarios']}", cells)
                self.assertEqual(stored['complete'], stored['scenarios'] - len(stored['failed']))
                self.assertEqual(split == 'dev', 'verdicts' in stored)
                if 'verdicts' in stored:
                    self.assertIn(f"{stored['verdicts_right']} de {stored['verdicts']}", cells)
                self.assertIn(str(stored['tool_calls']), cells)
                tokens = f"{stored['tokens']:,}".replace(',', '.')
                # A line break can fall anywhere in the sentence.
                prose = ' '.join(text.split())
                self.assertIn(f"{stored['model_calls']} llamadas al modelo y {tokens} tokens", prose)
                self.assertIn(stored['measured_on'], prose)
                for scenario in stored['failed']:
                    self.assertIn(f'Falla `{scenario}`', prose)

    def test_whether_the_model_can_be_told_from_the_rules(self):
        """The scenarios that only one of them completes. Of the verdicts there is only the count."""
        for split, stored in self.stored['runs'].items():
            rules, model = set(self.stored['rules'][split]['failed']), set(stored['failed'])
            with self.subTest(split=split):
                p = mcnemar(len(rules - model), len(model - rules))
                self.assertEqual(stored['p_against_rules']['complete'], round(p, 3))
        # With one verdict of difference, p is 1 whichever ones they are.
        dev, rules = self.stored['runs']['dev'], self.stored['rules']['dev']
        self.assertEqual(abs(dev['verdicts_right'] - rules['verdicts_right']), 1)
        self.assertEqual({mcnemar(both + 1, both) for both in range(4)}, {dev['p_against_rules']['verdicts_right']})
