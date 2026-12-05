"""
Integridad del conjunto de evaluación de la búsqueda (users/search_eval/data).

Un error en los datos no rompe nada a la vista: solo cambia las cifras. Estas
pruebas buscan los errores típicos al editar los JSON (un oficio mal escrito,
una especialidad que nadie tiene, una consulta sin respuesta posible).
Sin base de datos.
"""
from collections import Counter, defaultdict

from django.test import SimpleTestCase

from users.models import WorkerProfile
from users.search_eval.dataset import SPLITS, judgments, load_queries, load_workers


class EvalDatasetTests(SimpleTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.workers = load_workers()
        cls.queries = load_queries()
        cls.trades = {worker.trade for worker in cls.workers}

    def test_ids_and_texts_are_unique(self):
        for values in (
            [worker.id for worker in self.workers],
            [query.id for query in self.queries],
            [query.text.lower() for query in self.queries],
            [worker.bio.strip() for worker in self.workers],
        ):
            repeated = [value for value, count in Counter(values).items() if count > 1]
            self.assertEqual(repeated, [])

    def test_workers_are_complete(self):
        for worker in self.workers:
            with self.subTest(worker=worker.id):
                self.assertTrue(worker.bio.strip())
                self.assertTrue(worker.skills)
                self.assertTrue(0 <= worker.rating <= 5)

    def test_professions_exist_and_each_trade_has_only_one(self):
        valid = set(WorkerProfile.ProfessionChoices.values)
        by_trade = defaultdict(set)
        for worker in self.workers:
            self.assertIn(worker.profession, valid, worker.id)
            by_trade[worker.trade].add(worker.profession)
        mixed = {trade: professions for trade, professions in by_trade.items() if len(professions) > 1}
        self.assertEqual(mixed, {})

    def test_every_trade_has_more_than_one_worker(self):
        # Con uno solo, el orden dentro del oficio no se pondría a prueba.
        counts = Counter(worker.trade for worker in self.workers)
        self.assertEqual({trade: n for trade, n in counts.items() if n < 2}, {})

    def test_query_trades_exist(self):
        for query in self.queries:
            with self.subTest(query=query.id):
                self.assertIn(query.trade, self.trades)
                self.assertLessEqual(query.also, self.trades)
                self.assertNotIn(query.trade, query.also)
                if query.also:
                    # Sin especialidades, otro oficio nunca cuenta (dataset.grade).
                    self.assertTrue(query.skills)

    def test_every_query_skill_belongs_to_a_worker_that_counts(self):
        for query in self.queries:
            counted = {query.trade} | query.also
            held = set().union(*(worker.skills for worker in self.workers if worker.trade in counted))
            with self.subTest(query=query.id):
                self.assertLessEqual(query.skills, held)

    def test_every_query_has_relevant_workers(self):
        for query in self.queries:
            judged = judgments(query, self.workers)
            with self.subTest(query=query.id):
                self.assertTrue(judged)
                if query.skills:
                    self.assertIn(2, judged.values())

    def test_splits(self):
        counts = Counter(query.split for query in self.queries)
        self.assertLessEqual(set(counts), set(SPLITS))
        self.assertTrue(0.3 <= counts["test"] / len(self.queries) <= 0.5, counts)
