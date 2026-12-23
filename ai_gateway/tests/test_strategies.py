"""Quién contesta primero entre los que pueden, con cada estrategia."""
from django.test import SimpleTestCase

from ai_gateway.strategies import STRATEGIES

from .helpers import call, deployment

MODELS = [deployment(name, requests_per_day=100) for name in ('a', 'b', 'c')]


class StrategyTests(SimpleTestCase):

    def order(self, strategy, **calls):
        return [model.id for model in STRATEGIES[strategy](MODELS, {name: calls.get(name, []) for name in ('a', 'b', 'c')})]

    def test_without_calls_all_keep_the_order_of_the_route(self):
        for strategy in STRATEGIES:
            with self.subTest(strategy=strategy):
                self.assertEqual(self.order(strategy), ['a', 'b', 'c'])

    def test_priority_ignores_what_happened(self):
        self.assertEqual(self.order('priority', a=[call('a', latency_ms=9_000)] * 80), ['a', 'b', 'c'])

    def test_round_robin_takes_the_one_that_has_waited_longest(self):
        self.assertEqual(self.order('round_robin', a=[call('a', ago=10)], b=[call('b', ago=30)]), ['c', 'b', 'a'])

    def test_most_quota_left(self):
        calls = {'a': [call('a')] * 50, 'b': [call('b')] * 10, 'c': [call('c')] * 30}
        self.assertEqual(self.order('most_quota_left', **calls), ['b', 'c', 'a'])

    def test_lowest_latency_uses_the_median_of_the_answers(self):
        calls = {
            'a': [call('a', latency_ms=ms) for ms in (900, 950, 1_000)],
            # Un caso muy lento no la descarta, y un fallo rápido no la premia.
            'b': [call('b', latency_ms=ms) for ms in (500, 520, 9_000)] + [call('b', outcome='http_error', latency_ms=1)],
            'c': [call('c', latency_ms=700)],
        }
        self.assertEqual(self.order('lowest_latency', **calls), ['b', 'c', 'a'])

    def test_lowest_latency_measures_the_ones_it_does_not_know(self):
        self.assertEqual(self.order('lowest_latency', a=[call('a', latency_ms=100)]), ['b', 'c', 'a'])
