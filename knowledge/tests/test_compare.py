"""Tests de cómo se elige el mínimo y se mide la abstención, sin base."""
from django.test import SimpleTestCase

from knowledge.eval.compare import abstention, choose_minimum, keys_of, measure
from knowledge.eval.dataset import EvalQuestion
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
