"""
Métricas de ranking y regla de relevancia de users/search_eval, con valores
calculados a mano. Sin base de datos.
"""
from decimal import Decimal

from django.test import SimpleTestCase

from users.search_eval.dataset import EvalQuery, EvalWorker, grade, judgments
from users.search_eval.metrics import ndcg_at_k, precision_at_k, recall_at_k, reciprocal_rank
from users.search_eval.report import markdown_table, summarize


def worker(id, trade, *skills):
    return EvalWorker(
        id=id, profession="OTHER", trade=trade, skills=frozenset(skills),
        rating=Decimal("4.0"), years=1, bio="bio",
    )


def query(id, trade, skills=(), also=(), split="dev"):
    return EvalQuery(
        id=id, split=split, text=id, trade=trade,
        skills=frozenset(skills), also=frozenset(also),
    )


class RankingMetricsTests(SimpleTestCase):

    def test_ndcg_is_one_for_the_ideal_order(self):
        self.assertEqual(ndcg_at_k(['a', 'b', 'c'], {'a': 2, 'b': 1}, 5), 1.0)

    def test_ndcg_by_hand(self):
        # DCG = (2^1 - 1)/log2(2) + (2^2 - 1)/log2(3) = 1 + 1,8928 = 2,8928
        # IDCG = (2^2 - 1)/log2(2) + (2^1 - 1)/log2(3) = 3 + 0,6309 = 3,6309
        self.assertAlmostEqual(ndcg_at_k(['b', 'a'], {'a': 2, 'b': 1}, 5), 0.7967, places=4)

    def test_ndcg_only_looks_at_the_top_k(self):
        self.assertEqual(ndcg_at_k(['x', 'y', 'a'], {'a': 2}, 2), 0.0)
        self.assertEqual(ndcg_at_k([], {'a': 2}, 5), 0.0)

    def test_reciprocal_rank_uses_the_first_relevant_position(self):
        self.assertAlmostEqual(reciprocal_rank(['x', 'y', 'a', 'b'], {'a': 1, 'b': 2}, 10), 1 / 3)
        self.assertEqual(reciprocal_rank(['x', 'y'], {'a': 1}, 10), 0.0)
        self.assertEqual(reciprocal_rank(['x', 'a'], {'a': 1}, 1), 0.0)

    def test_precision_counts_empty_slots_as_misses(self):
        self.assertEqual(precision_at_k(['a'], {'a': 1}, 5), 0.2)
        self.assertEqual(precision_at_k(['a', 'x', 'b'], {'a': 2, 'b': 1}, 5), 0.4)

    def test_recall_is_the_share_of_relevant_workers_found(self):
        judged = {'a': 2, 'b': 1, 'c': 1, 'd': 1}
        self.assertEqual(recall_at_k(['a', 'x', 'c'], judged, 10), 0.5)
        self.assertEqual(recall_at_k(['a', 'b', 'c', 'd'], judged, 2), 0.5)


class RelevanceRuleTests(SimpleTestCase):

    def test_grades(self):
        q = query('q', 'plomeria', skills=['destapes'], also=['albanileria'])
        self.assertEqual(grade(q, worker('w', 'plomeria', 'destapes', 'fugas')), 2)
        self.assertEqual(grade(q, worker('w', 'plomeria', 'calentadores')), 1)
        self.assertEqual(grade(q, worker('w', 'albanileria', 'destapes')), 1)
        self.assertEqual(grade(q, worker('w', 'albanileria', 'enchape')), 0)
        self.assertEqual(grade(q, worker('w', 'pintura', 'destapes')), 0)

    def test_a_query_without_skills_takes_any_worker_of_its_trade(self):
        q = query('q', 'pintura')
        workers = [worker('a', 'pintura', 'fachadas'), worker('b', 'pintura'), worker('c', 'carpinteria')]
        self.assertEqual(judgments(q, workers), {'a': 1, 'b': 1})


class ReportTests(SimpleTestCase):

    def test_summary_averages_by_split_and_table(self):
        workers = [worker('a', 'pintura', 'fachadas'), worker('b', 'carpinteria')]
        queries = [
            query('q1', 'pintura', skills=['fachadas'], split='dev'),
            query('q2', 'carpinteria', split='test'),
        ]
        results = {'q1': [('a', 0.91234), ('b', 0.1)], 'q2': []}

        report = summarize(queries, workers, results)

        self.assertEqual(report['per_query']['q1']['ranking'], [['a', 2, 0.9123], ['b', 0, 0.1]])
        self.assertEqual(report['summary']['dev']['ndcg@5'], 1.0)
        self.assertEqual(report['summary']['test']['zero_results'], 1.0)
        self.assertEqual(report['summary']['all']['queries'], 2)
        self.assertEqual(report['summary']['all']['mrr@10'], 0.5)

        table = markdown_table({'tfidf': report}).splitlines()
        self.assertEqual(table[0], '| Estrategia | NDCG@5 | MRR@10 | P@5 | Recall@10 | Sin resultados |')
        self.assertEqual(table[2], '| tfidf | 0.500 | 0.500 | 0.100 | 0.500 | 50% |')
