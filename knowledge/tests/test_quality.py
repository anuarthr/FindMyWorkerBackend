"""
La medición con las 60 preguntas, contra PostgreSQL: falla si la búsqueda cambia.

Si el cambio es a propósito, actualiza eval/baseline.json, los mínimos de retrieval.py y
las tablas de docs/KNOWLEDGE_RAG.md con lo que diga evaluate_knowledge.
"""
import json
from pathlib import Path

from django.test import TestCase

from knowledge import eval as evaluation
from knowledge.eval.dataset import SPLITS
from knowledge.management.commands.evaluate_knowledge import evaluate
from knowledge.models import Passage
from knowledge.retrieval import MIN_WORD_SCORE

BASELINE = json.loads((Path(evaluation.__file__).parent / 'baseline.json').read_text(encoding='utf-8'))


class QualityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.figures = evaluate('e5-small', SPLITS)

    def test_the_figures_are_the_published_ones(self):
        """Orden, diferencias y abstención de cada mitad, como en baseline.json"""
        for split in SPLITS:
            expected = BASELINE[split]
            for system, metrics in expected['systems'].items():
                for metric, value in metrics.items():
                    with self.subTest(split=split, system=system, metric=metric):
                        measured = self.figures[split]['systems'][system][metric]['mean']
                        self.assertAlmostEqual(measured, value, delta=0.001)
            for pair, difference in expected['differences'].items():
                for name, value in difference.items():
                    with self.subTest(split=split, pair=pair, name=name):
                        measured = self.figures[split]['differences'][pair][name]
                        self.assertAlmostEqual(measured, value, delta=0.001)
            for signal, values in expected['abstention'].items():
                for name, value in values.items():
                    with self.subTest(split=split, signal=signal, name=name):
                        self.assertAlmostEqual(self.figures[split]['abstention'][signal][name], value, delta=0.001)

    def test_the_minimum_in_use_is_the_one_dev_gives(self):
        """MIN_WORD_SCORE es el que sale de dev con la regla escrita"""
        self.assertAlmostEqual(self.figures['dev']['abstention']['words']['minimum'], MIN_WORD_SCORE, delta=0.001)

    def test_measuring_leaves_the_table_as_it_was(self):
        """La medición deshace su carga"""
        self.assertFalse(Passage.objects.exists())
