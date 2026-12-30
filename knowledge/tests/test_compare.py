"""Tests de cómo se elige el mínimo, se mide la abstención y se publican las cifras, sin base."""
import json
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from knowledge import eval as evaluation
from knowledge.eval.compare import COMPARISONS, abstention, choose_minimum, keys_of, measure
from knowledge.eval.dataset import SPLITS, EvalQuestion, load_questions
from knowledge.eval.vectors import vectors_file
from knowledge.retrieval import Ranking


def question(key, relevant):
    return EvalQuestion(id=key, split='dev', text=key, relevant=relevant)


class CompareTests(SimpleTestCase):
    def setUp(self):
        self.questions = [question('a', {'x': 2}), question('b', {'y': 2}), question('n', {})]
        self.rankings = {
            'a': Ranking([('x', 3.0), ('y', 1.0)], [('y', 0.9), ('x', 0.8)], 'm'),
            'b': Ranking([('x', 2.0), ('y', 1.0)], [('y', 0.7)], 'm'),
            'n': Ranking([('x', 1.0)], [('x', 0.8)], 'm'),
        }

    def test_the_minimum_separates_the_two_kinds(self):
        """Entre las que tienen respuesta y las que no: el punto medio"""
        minimum = choose_minimum(self.questions, self.rankings, 'words')

        self.assertEqual(minimum, 1.5)
        self.assertEqual(
            abstention(self.questions, self.rankings, 'words', minimum),
            {'minimum': 1.5, 'answered': 1, 'abstained': 1, 'balanced': 1},
        )

    def test_a_question_without_words_scores_zero(self):
        """Una pregunta sin ninguna palabra en las fuentes no se contesta"""
        self.rankings['n'] = Ranking([], [('x', 0.8)], 'm')

        self.assertEqual(choose_minimum(self.questions, self.rankings, 'words'), 1.0)

    def test_measures_only_the_questions_with_an_answer(self):
        """El orden se mide con las dos que tienen respuesta"""
        systems = measure(self.questions, self.rankings)['systems']

        self.assertEqual(systems['words']['recall@5']['mean'], 1.0)
        self.assertEqual(systems['words']['mrr@10']['mean'], 0.75)  # primera y segunda
        self.assertEqual(systems['vectors']['mrr@10']['mean'], 0.75)

    def test_the_hybrid_joins_the_two_lists(self):
        """«y» va primera en el híbrido de b: segunda por palabras y primera por vectores"""
        self.assertEqual(keys_of(self.rankings['b'], 'hybrid'), ['y', 'x'])
        self.assertEqual(keys_of(self.rankings['b'], 'words'), ['x', 'y'])


class PublishedFiguresTests(SimpleTestCase):
    """Las cifras salen de PostgreSQL y las repite test_quality.py. Aquí, que el fichero diga lo que el documento."""

    def setUp(self):
        self.baseline = json.loads((Path(evaluation.__file__).parent / 'baseline.json').read_text(encoding='utf-8'))
        self.document = (Path(settings.BASE_DIR) / 'docs' / 'KNOWLEDGE_RAG.md').read_text(encoding='utf-8')

    def test_the_questions_the_date_and_the_vectors(self):
        """Cuántas preguntas tiene cada mitad, cuándo se midió y con qué vectores"""
        for split in SPLITS:
            answerable = [question.answerable for question in load_questions() if question.split == split]
            self.assertEqual(self.baseline['questions'], {
                'answerable': answerable.count(True), 'unanswerable': answerable.count(False),
            })
        self.assertIn(f"Medido con PostgreSQL 15 en la CI el {self.baseline['measured_on']}", self.document)
        vectors = json.loads(vectors_file('e5-small').read_text(encoding='utf-8'))
        self.assertTrue(vectors['original_model'].startswith(self.baseline['vectors_model']))

    def test_the_differences_are_the_ones_of_the_document(self):
        """La media y el intervalo de cada diferencia, en dev y en test"""
        names = {'words': 'palabras', 'vectors': 'vectores', 'hybrid': 'las dos'}
        for first, second in COMPARISONS:
            row = re.search(rf'(?m)^\| {names[first]} menos {names[second]} \|(.+)$', self.document)[1]
            written = [float(number.replace(',', '.')) for number in re.findall(r'[+-]\d,\d{3}', row)]
            stored = [
                self.baseline[split]['differences'][f'{first} - {second}'][name]
                for split in SPLITS for name in ('mean', 'low', 'high')
            ]
            with self.subTest(first=first, second=second):
                self.assertEqual(written, stored)
