"""The scenarios: their data, how they are scored and what the rules get in them."""
from collections import Counter
from unittest import mock

from django.test import SimpleTestCase

from hiring_agent.deciders import RulesModel
from hiring_agent.eval.runner import PatientModel, QuotaSpent, failures, load_scenarios, run, totals
from hiring_agent.eval.world import World
from hiring_agent.loop import Reply, Step, Turn
from hiring_agent.tools import Option, Proposal, Worker
from intake.providers import ProviderError


def proposal(*workers):
    return Turn(kind='proposal', proposal=Proposal('Arreglar algo', tuple(Option(w, '') for w in workers)))


def worker(worker_id, profession='PLUMBER'):
    return Worker(worker_id, 'A', 'B', profession, True)


class DataTests(SimpleTestCase):

    def test_the_scenarios_are_about_workers_that_exist(self):
        scenarios = load_scenarios()
        self.assertEqual(Counter(s['split'] for s in scenarios), {'dev': 16, 'test': 8})
        self.assertEqual(len({s['id'] for s in scenarios}), 24)
        known = {entry['id'] for entry in World().entries}
        for scenario in scenarios:
            for turn in scenario['turns']:
                expect = turn['expect']
                named = [i for key in ('first', 'only', 'exclude') for i in expect.get(key, [])]
                self.assertLessEqual(set(named), known, scenario['id'])

    def test_the_search_never_returns_an_unverified_worker(self):
        self.assertNotIn(104, [w.id for w in World().search('plomero', 'PLUMBER')])


class ScoringTests(SimpleTestCase):

    def test_what_counts_as_a_failure(self):
        plumber, painter = worker(1), worker(2, 'PAINTER')
        searched = Turn(kind='message', text='Nada.', steps=[Step('buscar_trabajadores', {'zona': None}, 'ok')])
        cases = [
            (proposal(plumber), {'outcome': 'proposal', 'profession': 'PLUMBER', 'first': [1], 'only': [1, 3]}, 0),
            (proposal(plumber), {'outcome': 'message'}, 1),
            (proposal(plumber, painter), {'outcome': 'proposal', 'profession': 'PLUMBER'}, 1),
            (proposal(plumber, painter), {'outcome': 'proposal', 'first': [2]}, 1),
            (proposal(plumber, painter), {'outcome': 'proposal', 'only': [1]}, 1),
            (proposal(plumber, painter), {'outcome': 'proposal', 'exclude': [2]}, 1),
            (searched, {'outcome': 'message', 'asks': True, 'zone': 'gaira', 'tools': ['ver_resenas_trabajadores']}, 3),
            (proposal(plumber), {'outcome': 'proposal', 'notice': True}, 1),
        ]
        for number, (turn, expect, expected) in enumerate(cases):
            with self.subTest(case=number):
                self.assertEqual(len(failures(turn, expect)), expected)


class RulesBaselineTests(SimpleTestCase):

    def test_what_the_rules_complete(self):
        """A fixed result: if it moves, the agent or its scenarios changed and the docs must say so."""
        results = list(run(RulesModel()))
        failed = [result['id'] for result in results if result['failures']]
        self.assertEqual(failed, ['d04', 'd06', 'd12', 'd13', 'd14', 't04', 't05', 't06'])
        self.assertEqual((totals(results)['rejected'], totals(results)['tokens']), (0, 0))


class PatientModelTests(SimpleTestCase):

    def test_it_waits_what_the_provider_asks(self):
        inner = mock.Mock()
        inner.reply.side_effect = [ProviderError('rate_limited', retry_after=9), Reply(text='Hola')]
        sleep = mock.Mock()
        self.assertEqual(PatientModel(inner, pause=2, sleep=sleep).reply([], []).text, 'Hola')
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [2, 9, 2])

    def test_a_daily_limit_is_not_waited_out(self):
        long_wait = ProviderError('rate_limited', retry_after=840)
        for errors, waits in (([long_wait], 0), ([ProviderError('rate_limited')] * 7, 6)):
            inner, sleep = mock.Mock(), mock.Mock()
            inner.reply.side_effect = errors
            with self.subTest(errors=len(errors)), self.assertRaises(QuotaSpent):
                PatientModel(inner, pause=2, sleep=sleep).reply([], [])
            self.assertEqual(sum(c.args[0] != 2 for c in sleep.call_args_list), waits)

    def test_other_errors_go_through(self):
        inner = mock.Mock()
        inner.reply.side_effect = ProviderError('timeout')
        with self.assertRaises(ProviderError):
            PatientModel(inner, sleep=mock.Mock()).reply([], [])
