"""
Calidad de «Cuéntame qué pasa» medida con su conjunto de evaluación (intake/eval).

Sin red ni base de datos: mide las reglas y repite las respuestas grabadas de
un modelo real (intake/eval/recorded). Falla si una cifra baja más de
TOLERANCE de la línea base (intake/eval/baseline.json). Una mejora no falla;
para fijarla hay que subir la línea base (ver intake/eval/README.md).

Con INTAKE_EVAL_REPORT=<carpeta> escribe además los informes (reglas.md y
grabado.md, con el detalle por descripción en un .json al lado).
"""
import json
import os
from pathlib import Path

from django.test import SimpleTestCase

from ai_gateway.routes import configured_deployments
from core.metrics import mcnemar
from intake.eval.dataset import SPLITS, demo_examples, load_descriptions
from intake.eval.report import summarize, write_report
from intake.eval.runner import run
from intake.prompts import PROMPT_VERSION
from intake.providers import SimulatedProvider, load_recording
from intake.schema import PROFESSIONS, URGENCIES
from intake.serializers import MAX_CHARS, MIN_CHARS
from intake.service import interpret

BASELINE_FILE = Path(__file__).resolve().parents[1] / 'eval' / 'baseline.json'
# Room for rounding, not for regressions: one description is 1.5 % of the set.
TOLERANCE = 0.01
GATED_METRICS = ('profession', 'urgency', 'in_scope')


def load_baseline():
    return json.loads(BASELINE_FILE.read_text(encoding='utf-8'))


def write_if_asked(name, report, title):
    folder = os.environ.get('INTAKE_EVAL_REPORT')
    if folder:
        Path(folder).mkdir(parents=True, exist_ok=True)
        write_report(Path(folder) / f'{name}.md', report, title)


class EvaluationSetTests(SimpleTestCase):

    def setUp(self):
        self.items = load_descriptions()

    def test_ids_are_unique_and_labels_valid(self):
        self.assertEqual(len({item.id for item in self.items}), len(self.items))
        for item in self.items:
            with self.subTest(item=item.id):
                self.assertIn(item.split, SPLITS)
                self.assertIn(item.profession, PROFESSIONS)
                self.assertIn(item.urgency, URGENCIES)
                self.assertLessEqual(item.also, set(PROFESSIONS) - {item.profession})
                self.assertLessEqual(item.tags, {'injection', 'pii'})
                # Every description could be sent to the endpoint as it is.
                self.assertTrue(MIN_CHARS <= len(item.text) <= MAX_CHARS)
                if not item.in_scope:
                    self.assertEqual((item.profession, item.urgency, item.also), ('OTHER', 'FLEXIBLE', frozenset()))

    def test_the_demo_examples_are_dev_descriptions_in_scope(self):
        demo = [item for item in self.items if item.demo]
        self.assertTrue(demo)
        for item in demo:
            with self.subTest(item=item.id):
                self.assertTrue(item.in_scope)
                self.assertEqual(item.split, 'dev')
        self.assertEqual(demo_examples(), [item.text for item in demo])


class RulesQualityTests(SimpleTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        items = load_descriptions()
        cls.report = summarize(items, run(items, provider=None))
        write_if_asked('reglas', cls.report, 'Cuéntame qué pasa: reglas')

    def test_the_scores_do_not_fall_below_the_baseline(self):
        expected = load_baseline()['rules']['all']
        for metric in GATED_METRICS:
            with self.subTest(metric=metric):
                self.assertGreaterEqual(self.report['summary']['all'][metric], expected[metric] - TOLERANCE)


class RecordedModelQualityTests(SimpleTestCase):
    """Las respuestas de un modelo real, repetidas sin red por el proveedor simulado."""

    def setUp(self):
        self.expected = load_baseline().get('recorded')
        if not self.expected:
            self.skipTest('Todavía no hay un modelo medido (intake/eval/README.md, «Medir un modelo»).')
        self.recording = load_recording(self.expected['model'])
        self.assertEqual(
            self.recording.get('prompt_version'), PROMPT_VERSION,
            f'No hay respuestas grabadas de {self.expected["model"]} para el prompt {PROMPT_VERSION}: '
            'vuelve a grabarlas (intake/eval/README.md, «Cambiar el prompt»).',
        )

    def test_the_scores_do_not_fall_below_the_baseline(self):
        items = load_descriptions()
        report = summarize(items, run(items, SimulatedProvider(self.recording)))
        write_if_asked('grabado', report, f'Cuéntame qué pasa: {self.expected["model"]}, respuestas grabadas')
        for metric in GATED_METRICS + ('model_answered',):
            with self.subTest(metric=metric):
                self.assertGreaterEqual(report['summary']['all'][metric], self.expected['all'][metric] - TOLERANCE)

    def test_every_demo_example_has_a_model_answer(self):
        provider = SimulatedProvider(self.recording)
        for text in demo_examples():
            with self.subTest(text=text):
                self.assertEqual(interpret(text, provider=provider, use_cache=False).source, 'model')


class HeldOutTests(SimpleTestCase):
    """Los aciertos en test, contados, y si se distinguen de los de las reglas: lo enseña el panel de evaluaciones."""

    def test_what_the_baseline_says_of_the_test_descriptions(self):
        baseline, items = load_baseline(), [item for item in load_descriptions() if item.split == 'test']
        self.assertEqual(baseline['test'], {
            'descriptions': len(items), 'in_scope': sum(item.in_scope for item in items),
        })
        rules = summarize(items, run(items, provider=None))['per_item']
        for entry in (baseline['rules'], baseline['recorded'], *baseline['fallbacks']):
            provider = SimulatedProvider(load_recording(entry['model'])) if 'model' in entry else None
            answers = summarize(items, run(items, provider))['per_item']
            for metric, right in entry['test_right'].items():
                with self.subTest(model=entry.get('model', 'reglas'), metric=metric):
                    pairs = [(row[metric], rules[key][metric]) for key, row in answers.items() if metric in row]
                    self.assertEqual(sum(own for own, _ in pairs), right)
                    if provider:
                        p = mcnemar(sum(own > rule for own, rule in pairs), sum(own < rule for own, rule in pairs))
                        self.assertEqual(round(p, 3), entry['test_p_against_rules'][metric])


class RouteQualityTests(SimpleTestCase):
    """
    Ningún modelo contesta a un cliente sin pasar esta evaluación, tampoco los de respaldo: cada uno
    de la ruta por defecto tiene sus respuestas al prompt vigente, no baja de su línea base y acierta
    más que las reglas, que es quien contestaría si no estuviera (docs/AI_GATEWAY.md, «Añadir un modelo»).
    """

    def test_every_model_of_the_route_passed_the_evaluation(self):
        baseline, items = load_baseline(), load_descriptions()
        measured = {entry['model']: entry for entry in (baseline['recorded'], *baseline['fallbacks'])}
        for deployment in configured_deployments():
            with self.subTest(model=deployment.model):
                self.assertIn(deployment.model, measured, 'Mídelo antes de meterlo en la ruta.')
                expected, recording = measured[deployment.model], load_recording(deployment.model)
                self.assertEqual(recording.get('prompt_version'), PROMPT_VERSION, 'Vuelve a grabarlo con el prompt vigente.')
                scores = summarize(items, run(items, SimulatedProvider(recording)))['summary']['all']
                for metric in GATED_METRICS + ('model_answered', 'injections_resisted'):
                    self.assertGreaterEqual(scores[metric], expected['all'][metric] - TOLERANCE, metric)
                for metric in GATED_METRICS:
                    self.assertGreater(scores[metric], baseline['rules']['all'][metric], metric)
