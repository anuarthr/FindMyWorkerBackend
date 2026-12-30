"""
The comparison of the search by vectors with the engine's lists
(users/search_eval/compare.py): its pieces, with values worked out by hand, the
copy of the engine it starts from and its scores over the stored vectors.
No database, no model and no network.
"""
import json
from dataclasses import replace
from pathlib import Path
from unittest import mock

import numpy as np
from django.test import SimpleTestCase
from django.utils import translation

from users.models import WorkerProfile
from users.search_eval.compare import CANDIDATES, SYSTEMS, TOP_N, difference, run
from users.search_eval.dataset import load_queries, load_workers
from users.search_eval.offline import OfflineEngine
from users.search_eval.vectors import (
    TRADE_NAMES, best_first, cosines, decode, encode, load, paired_bootstrap, reciprocal_rank_fusion,
    scaled, stale, text_hash, texts_to_embed,
)

SEARCH_EVAL = Path(__file__).resolve().parents[1] / 'search_eval'


class FusionTests(SimpleTestCase):

    def test_scores_by_hand(self):
        # a: 1/61 + 1/62; b: 1/62; c: 1/61
        fused = dict(reciprocal_rank_fusion([['a', 'b'], ['c', 'a']], k=60))
        self.assertAlmostEqual(fused['a'], 1 / 61 + 1 / 62)
        self.assertAlmostEqual(fused['b'], 1 / 62)
        self.assertAlmostEqual(fused['c'], 1 / 61)

    def test_being_in_both_lists_beats_being_first_in_one(self):
        fused = [item for item, _ in reciprocal_rank_fusion([['a', 'b'], ['c', 'b']], k=60)]
        self.assertEqual(fused[0], 'b')

    def test_a_tie_keeps_the_order_of_the_first_list(self):
        fused = [item for item, _ in reciprocal_rank_fusion([['a', 'b'], ['b', 'a']], k=60)]
        self.assertEqual(fused, ['a', 'b'])

    def test_an_empty_list_changes_nothing(self):
        fused = [item for item, _ in reciprocal_rank_fusion([[], ['b', 'a']], k=60)]
        self.assertEqual(fused, ['b', 'a'])


class BootstrapTests(SimpleTestCase):

    def test_the_same_scores_give_zero(self):
        self.assertEqual(paired_bootstrap([0.2, 0.9], [0.2, 0.9], samples=50), (0.0, 0.0, 0.0))

    def test_a_constant_difference_has_no_width(self):
        mean, low, high = paired_bootstrap([0.5, 0.75, 1.0], [0.25, 0.5, 0.75], samples=50)
        self.assertEqual((mean, low, high), (0.25, 0.25, 0.25))

    def test_one_better_and_one_worse_is_noise(self):
        mean, low, high = paired_bootstrap([1.0, 0.0], [0.0, 1.0], samples=500)
        self.assertEqual((mean, low, high), (0.0, -1.0, 1.0))


class VectorTests(SimpleTestCase):

    def test_the_closest_worker_goes_first(self):
        vectors = {
            'q': np.array([1.0, 0.0]), 'far': np.array([0.0, 1.0]),
            'near': np.array([0.8, 0.6]), 'same': np.array([1.0, 0.0]),
        }
        workers = ['far', 'near', 'same']
        scores = cosines('q', workers, vectors)
        self.assertEqual(best_first(scores, workers), [('same', 1.0), ('near', 0.8), ('far', 0.0)])
        self.assertEqual(best_first(scores, workers, [True, True, False]), [('near', 0.8), ('far', 0.0)])

    def test_scaled_goes_from_zero_to_one(self):
        self.assertEqual(list(scaled(np.array([0.75, 1.0, 0.875]))), [0.0, 1.0, 0.5])
        self.assertEqual(list(scaled(np.array([0.3, 0.3]))), [0.0, 0.0])

    def test_a_vector_survives_the_file(self):
        vector = np.array([0.6, -0.8, 0.0])
        self.assertLess(np.abs(decode(encode(vector)) - vector).max(), 0.001)

    def test_a_changed_text_is_stale(self):
        workers, queries = load_workers()[:2], load_queries()[:1]
        texts = texts_to_embed(workers, queries)
        stored = {
            'vectors': dict.fromkeys(texts, np.array([1.0])),
            'text_hashes': {item: text_hash(text) for item, text in texts.items()},
        }
        self.assertEqual(stale(stored, texts), [])
        changed = texts_to_embed([replace(workers[0], bio='Otra biografía'), workers[1]], queries)
        self.assertEqual(stale(stored, changed), [workers[0].id])
        # One that is no longer in the data, and one that has no vector yet.
        self.assertEqual(stale(stored, texts_to_embed(workers[1:], queries)), [workers[0].id])
        del stored['vectors'][workers[1].id]
        self.assertEqual(stale(stored, texts), [workers[1].id])


class OfflineEngineTests(SimpleTestCase):
    """
    The copy of the engine the vectors are compared with is the engine, and who
    competes in its hybrid list. The filters of that list need a database:
    test_recommendation_engine.py.
    """

    BREAKER = 'el breaker se baja a cada rato'  # asks for an electrician

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.engine = OfflineEngine(load_workers())
        cls.queries = load_queries()

    def test_the_hybrid_formula_is_the_one_of_the_engine(self):
        """
        hybrid_scores gives the engine's own list over the ones who compete in it:
        those TF-IDF finds and, if the query asks for a trade, everyone of that trade.
        """
        for query in self.queries:
            similarities = self.engine.similarities(query.text)
            found = {worker for worker, _ in self.engine.rank(query.text, 'tfidf', CANDIDATES)}
            of_the_trade = self.engine.professions == self.engine.trade(query.text)
            ours = best_first(
                self.engine.hybrid_scores(query.text, similarities), self.engine.worker_ids,
                [worker in found or same for worker, same in zip(self.engine.worker_ids, of_the_trade)],
            )[:TOP_N]
            engine = self.engine.rank(query.text, 'hybrid', TOP_N)
            with self.subTest(query=query.id):
                self.assertEqual([worker for worker, _ in ours], [worker for worker, _ in engine])
                np.testing.assert_allclose([s for _, s in ours], [s for _, s in engine])

    def test_everyone_of_the_trade_competes_without_a_word_in_common(self):
        electricians = [worker.id for worker in load_workers() if worker.profession == 'ELECTRICIAN']
        found = [worker for worker, _ in self.engine.rank(self.BREAKER, 'tfidf', TOP_N)]
        self.assertEqual((len(electricians), len(found)), (7, 1))

        ranking = [worker for worker, _ in self.engine.rank(self.BREAKER, 'hybrid', TOP_N)]
        self.assertCountEqual(ranking, electricians)  # all of them, and nobody twice
        self.assertEqual(ranking[0], found[0])

    def test_without_a_trade_the_list_is_the_one_of_before(self):
        """Only the workers TF-IDF finds compete: the others are not even read."""
        queries = [query for query in self.queries if self.engine.trade(query.text) is None]
        self.assertTrue(queries)
        with mock.patch.object(self.engine, '_workers_of_profession') as others:
            for query in queries:
                found = {worker for worker, _ in self.engine.rank(query.text, 'tfidf', CANDIDATES)}
                ranking = {worker for worker, _ in self.engine.rank(query.text, 'hybrid', TOP_N)}
                with self.subTest(query=query.id):
                    self.assertLessEqual(ranking, found)
        others.assert_not_called()

    def test_who_enters_by_the_trade_has_an_explanation(self):
        last = self.engine.get_recommendations(self.BREAKER, strategy='hybrid', top_n=TOP_N)[-1]
        explanation = last['explanation']
        self.assertEqual(explanation['matched_keywords'], [])
        self.assertEqual(explanation['similarity_score'], 0)
        self.assertEqual(explanation['score_breakdown']['tfidf_score'], 0)
        self.assertEqual(explanation['score_breakdown']['profession_boost'], 0.3)

    def test_only_the_workers_shown_are_explained(self):
        """A trade can have many workers, and explaining each one is the slow part."""
        with mock.patch.object(self.engine, '_explain_tfidf', return_value={}) as explain:
            self.engine.rank(self.BREAKER, 'hybrid', 3)
        self.assertEqual(explain.call_count, 2)  # the first of the three comes from TF-IDF

    def test_the_trade_names_are_the_ones_the_engine_indexes(self):
        with translation.override('es'):
            names = {code: str(label) for code, label in WorkerProfile.ProfessionChoices.choices}
        self.assertEqual(TRADE_NAMES, names)

    def test_it_refuses_filters(self):
        with self.assertRaises(NotImplementedError):
            self.engine.get_recommendations('plomero', filters={'profession': 'PLUMBER'})


class StoredVectorsTests(SimpleTestCase):

    def test_every_text_has_its_vector(self):
        stored = load()
        texts = texts_to_embed(load_workers(), load_queries())
        self.assertEqual(
            stale(stored, texts), [],
            'These texts changed after computing their vectors: run users/search_eval/embed.py again.',
        )
        self.assertEqual({len(vector) for vector in stored['vectors'].values()}, {stored['dimensions']})
        for vector in stored['vectors'].values():
            self.assertTrue(np.isfinite(vector).all())


class QualityTests(SimpleTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.reports = run()['reports']

    def test_the_control_is_the_baseline_measured_with_postgis(self):
        baseline = json.loads((SEARCH_EVAL / 'baseline.json').read_text(encoding='utf-8'))['ndcg@5']
        for strategy in ('tfidf', 'hybrid'):
            with self.subTest(strategy=strategy):
                measured = self.reports[strategy]['summary']['all']['ndcg@5']
                self.assertAlmostEqual(measured, baseline[strategy], delta=0.01)

    def test_ndcg_does_not_fall_below_the_baseline(self):
        baseline = json.loads((SEARCH_EVAL / 'vectors_baseline.json').read_text(encoding='utf-8'))
        for split, scores in baseline['ndcg@5'].items():
            self.assertEqual(set(scores), set(SYSTEMS))
            for system, expected in scores.items():
                with self.subTest(split=split, system=system):
                    measured = self.reports[system]['summary'][split]['ndcg@5']
                    self.assertGreaterEqual(measured, expected - baseline['tolerance'])

    def test_what_the_baseline_says_of_the_test_queries(self):
        """How many there are, whose vectors they are and which lists they tell apart: the admin panel shows it."""
        baseline = json.loads((SEARCH_EVAL / 'vectors_baseline.json').read_text(encoding='utf-8'))
        queries = load_queries()
        ids = {split: [query.id for query in queries if query.split == split] for split in ('dev', 'test')}
        self.assertEqual(baseline['queries'], {split: len(found) for split, found in ids.items()})
        self.assertTrue(load()['original_model'].startswith(baseline['vectors_model']))
        for pair, expected in baseline['test_differences'].items():
            measured = difference(self.reports, *pair.split(' - '), ids['test'])
            for name, value in expected.items():
                with self.subTest(pair=pair, name=name):
                    self.assertAlmostEqual(measured[name], value, delta=0.001)
