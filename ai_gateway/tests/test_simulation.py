"""
Un día simulado con el enrutador de verdad: lo que un respaldo tiene que conseguir (sin red ni base).

Las cotas son holgadas a propósito. Vigilan que un cambio en las cuotas, las
pausas o el cortacircuitos no deje peticiones sin contestar ni a la gente
esperando; las cifras del documento salen de simulate_gateway.
"""
import json
from pathlib import Path

from django.test import SimpleTestCase

from ai_gateway import simulation
from ai_gateway.catalog import CATALOG
from ai_gateway.simulation import NO_FALLBACK, POLICIES, SCENARIOS, Bucket, compare, run_day
from ai_gateway.simulation import MIDNIGHT
from ai_gateway.strategies import STRATEGIES

MODELS = CATALOG[:2]
BY_NAME = {scenario.name: scenario for scenario in SCENARIOS}


class SimulationTests(SimpleTestCase):

    def test_the_quota_refills_little_by_little(self):
        bucket = Bucket(100, 24 * 3600)
        bucket.level = 0
        # Una petición cada 864 segundos, como dice la cabecera de Groq.
        self.assertAlmostEqual(bucket.seconds_until(1, MIDNIGHT), 864)

    def test_the_same_seed_gives_the_same_day(self):
        day = run_day(BY_NAME['burst'], 'priority', 3, MODELS)
        self.assertEqual(day, run_day(BY_NAME['burst'], 'priority', 3, MODELS))
        self.assertEqual((day['requests'], len(day['waits'])), (40, 40))

    def test_a_busy_day_does_not_end_when_the_first_model_runs_out(self):
        results = compare(BY_NAME['busy'], runs=2, deployments=MODELS)
        # Un modelo da 90 llamadas de las 240; dos, 180.
        self.assertAlmostEqual(results[NO_FALLBACK]['answered'], 90 / 240, delta=0.01)
        for strategy in STRATEGIES:
            with self.subTest(strategy=strategy):
                self.assertAlmostEqual(results[strategy]['answered'], 180 / 240, delta=0.01)
                # La pasarela cuenta su cuota: el proveedor apenas tiene que decir que no.
                self.assertLessEqual(results[strategy]['rejected_per_day'], 2)

    def test_the_stored_figures_are_the_ones_of_that_day(self):
        """simulation_baseline.json: lo que enseña el panel de evaluaciones"""
        file = Path(simulation.__file__).parent / 'simulation_baseline.json'
        stored = json.loads(file.read_text(encoding='utf-8'))
        self.assertEqual(stored['models'], [deployment.model for deployment in MODELS])
        scenario = BY_NAME[stored['scenario']]
        self.assertEqual(stored['requests'], scenario.requests)
        self.assertEqual(tuple(stored['answered']), POLICIES)
        results = compare(scenario, runs=1, deployments=MODELS)
        for policy, answered in stored['answered'].items():
            with self.subTest(policy=policy):
                self.assertAlmostEqual(results[policy]['answered'], answered, delta=0.01)

    def test_with_the_first_model_down_the_fallback_answers(self):
        results = compare(BY_NAME['outage'], runs=2, deployments=MODELS)
        self.assertLess(results[NO_FALLBACK]['answered'], 0.85)
        self.assertGreater(results['priority']['answered'], 0.99)
        # El cortacircuitos: solo esperan al modelo caído las primeras y las que lo prueban.
        # Y esperan cinco segundos, no los doce de quien no tiene a otro a quien preguntar.
        self.assertLess(results['priority']['p95_ms'], 5_000 + 2_000)
        self.assertLess(results['priority']['p50_ms'], 1_500)
