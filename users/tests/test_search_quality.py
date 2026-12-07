"""
Calidad de la búsqueda medida con el conjunto de evaluación (users/search_eval).

Crea los trabajadores sintéticos en la base de pruebas, pasa las consultas por
el RecommendationEngine real con cada estrategia y compara el NDCG@5 con la
línea base de users/search_eval/baseline.json: falla si una estrategia baja
más de TOLERANCE. Una mejora no falla; para fijarla hay que subir la línea
base (ver users/search_eval/README.md).

Con SEARCH_EVAL_REPORT=<ruta .md> escribe además el informe: tablas en esa
ruta y el detalle por consulta en un .json al lado.
"""
import json
import os
from pathlib import Path

from django.test import TestCase

from users.search_eval.dataset import load_queries, load_workers
from users.search_eval.report import summarize, write_report
from users.search_eval.runner import STRATEGIES, TOP_N, create_workers, rank_queries

BASELINE_FILE = Path(__file__).resolve().parents[1] / "search_eval" / "baseline.json"
# Margen para redondeos o un cambio de versión de scikit-learn, no para regresiones.
TOLERANCE = 0.01


class SearchQualityTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        workers = load_workers()
        queries = load_queries()
        by_profile = create_workers(workers)
        cls.reports = {
            strategy: summarize(queries, workers, rank_queries(queries, strategy, by_profile))
            for strategy in STRATEGIES
        }
        report_path = os.environ.get("SEARCH_EVAL_REPORT")
        if report_path:
            write_report(Path(report_path), cls.reports, TOP_N)

    def test_ndcg_does_not_fall_below_the_baseline(self):
        baseline = json.loads(BASELINE_FILE.read_text(encoding="utf-8"))["ndcg@5"]
        for strategy in STRATEGIES:
            with self.subTest(strategy=strategy):
                measured = self.reports[strategy]["summary"]["all"]["ndcg@5"]
                self.assertGreaterEqual(measured, baseline[strategy] - TOLERANCE)

    def test_only_the_synthetic_workers_are_ranked(self):
        # Un trabajador ajeno al conjunto (por ejemplo, de una migración de
        # datos) contaría como irrelevante y bajaría las cifras sin avisar.
        for strategy, report in self.reports.items():
            ranked = {row[0] for query in report["per_query"].values() for row in query["ranking"]}
            with self.subTest(strategy=strategy):
                self.assertEqual({worker for worker in ranked if worker.startswith("other-")}, set())
