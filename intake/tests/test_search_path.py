"""
«Cuéntame qué pasa» de punta a punta: de la descripción a los trabajadores
que ve el cliente (intake/eval/search.py).

Crea los trabajadores sintéticos de la evaluación de la búsqueda en la base de
pruebas, pasa cada descripción por interpret() y su solicitud por el
RecommendationEngine real, como la manda el frontend, y compara el NDCG@5 de
cada camino con intake/eval/search_baseline.json: falla si uno baja más de
TOLERANCE. Una mejora no falla; para fijarla hay que subir la línea base
(intake/eval/README.md, «De punta a punta»).

Con INTAKE_SEARCH_REPORT=<ruta .md> escribe además el informe: tablas en esa
ruta y, en un .json al lado, qué buscó cada camino y qué salió.
"""
import json
import os
from pathlib import Path

from django.test import TestCase

from intake.eval.search import (
    BASELINE_FILE, PATHS, STRATEGIES, build_searches, load_queries, write_report,
)
from intake.prompts import PROMPT_VERSION
from intake.providers import SimulatedProvider
from users.search_eval.dataset import load_workers
from users.search_eval.report import summarize
from users.search_eval.runner import TOP_N, create_workers, rank_searches

# Margen para redondeos o un cambio de versión de scikit-learn, no para
# regresiones: una descripción es el 1,7 % de las 59.
TOLERANCE = 0.01


class SearchPathTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.baseline = json.loads(BASELINE_FILE.read_text(encoding='utf-8'))
        workers = load_workers()
        queries = load_queries()
        by_profile = create_workers(workers)
        provider = SimulatedProvider.for_model(cls.baseline['model'])
        cls.searches, cls.sources = {}, {}
        for path in PATHS:
            cls.searches[path], cls.sources[path] = build_searches(queries, path, provider)
        cls.reports = {
            (path, strategy): summarize(queries, workers, rank_searches(cls.searches[path], strategy, by_profile))
            for path in PATHS
            for strategy in STRATEGIES
        }
        report_path = os.environ.get('INTAKE_SEARCH_REPORT')
        if report_path:
            write_report(Path(report_path), cls.reports, cls.searches, TOP_N)

    def test_the_recorded_model_answered_every_description(self):
        # Sin respuesta grabada contestan las reglas, y el camino del modelo
        # mediría las reglas sin avisar.
        self.assertEqual(self.baseline['prompt_version'], PROMPT_VERSION)
        self.assertEqual({source for source in self.sources['model'].values()}, {'model'})

    def test_ndcg_does_not_fall_below_the_baseline(self):
        for (path, strategy), report in self.reports.items():
            with self.subTest(path=path, strategy=strategy):
                measured = report['summary']['all']['ndcg@5']
                self.assertGreaterEqual(measured, self.baseline['ndcg@5'][path][strategy] - TOLERANCE)

    def test_only_the_synthetic_workers_are_ranked(self):
        for (path, strategy), report in self.reports.items():
            ranked = {row[0] for query in report['per_query'].values() for row in query['ranking']}
            with self.subTest(path=path, strategy=strategy):
                self.assertEqual({worker for worker in ranked if worker.startswith('other-')}, set())
