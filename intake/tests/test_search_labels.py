"""
Las etiquetas de la evaluación de punta a punta (intake/eval/data/search_labels.json)
y la búsqueda que sale de una solicitud. Sin base de datos.
"""
from django.test import SimpleTestCase

from intake.eval.dataset import load_descriptions
from intake.eval.search import build_searches, load_queries, search_for, without_workers
from users.search_eval.dataset import judgments, load_workers


def request(in_scope=True, profession='PLUMBER', search_query='destapar lavaplatos'):
    return {
        'in_scope': in_scope, 'profession': profession, 'urgency': 'SOON',
        'summary': '', 'search_query': search_query, 'questions': [],
    }


class LabelsTests(SimpleTestCase):

    def setUp(self):
        self.queries = load_queries()
        self.workers = load_workers()

    def test_every_description_in_scope_is_labelled_or_listed_once(self):
        in_scope = [item.id for item in load_descriptions() if item.in_scope]
        labelled = [query.id for query in self.queries]
        unmeasured = list(without_workers())
        self.assertEqual(len(labelled), len(set(labelled)))
        self.assertEqual(set(labelled) & set(unmeasured), set())
        self.assertEqual(sorted(labelled + unmeasured), sorted(in_scope))

    def test_trades_and_skills_exist_among_the_workers(self):
        skills_by_trade = {}
        for worker in self.workers:
            skills_by_trade.setdefault(worker.trade, set()).update(worker.skills)
        for query in self.queries:
            with self.subTest(query=query.id):
                self.assertIn(query.trade, skills_by_trade)
                self.assertLessEqual(query.also, set(skills_by_trade) - {query.trade})
                offered = set().union(*(skills_by_trade[trade] for trade in {query.trade} | query.also))
                self.assertLessEqual(query.skills, offered)

    def test_every_labelled_description_has_a_worker_that_solves_it(self):
        for query in self.queries:
            with self.subTest(query=query.id):
                self.assertIn(2, judgments(query, self.workers).values())


class SearchForTests(SimpleTestCase):

    def test_the_trade_becomes_a_filter(self):
        self.assertEqual(search_for(request()), ('destapar lavaplatos', {'profession': 'PLUMBER'}))

    def test_other_searches_every_trade(self):
        self.assertEqual(search_for(request(profession='OTHER')), ('destapar lavaplatos', {}))

    def test_out_of_scope_offers_no_search(self):
        self.assertIsNone(search_for(request(in_scope=False)))

    def test_the_text_path_sends_the_description_without_a_filter(self):
        queries = load_queries()[:2]
        searches, sources = build_searches(queries, 'text')
        self.assertEqual(searches, {query.id: (query.text, {}) for query in queries})
        self.assertEqual(sources, {})

    def test_the_rules_path_sends_what_the_rules_ask(self):
        query = next(query for query in load_queries() if query.id == 'plu-01')
        searches, sources = build_searches([query], 'rules', provider=object())
        self.assertEqual(sources, {'plu-01': 'rules'})
        self.assertEqual(searches['plu-01'], (query.text, {'profession': 'PLUMBER'}))
