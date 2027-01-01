"""
Lo que dijo el revisor de cada respuesta grabada, leído otra vez con el código de hoy (sin red ni base).

Si cambian sus instrucciones, su modelo o un texto de las fuentes, lo grabado ya no vale: se afina con
dev (evaluate_review --ask) y se actualizan review-baseline.json y docs/KNOWLEDGE_RAG.md. Las frases de
test solo dan una cifra limpia la primera vez: para medir a otro revisor hacen falta respuestas nuevas.
"""
import json
from pathlib import Path

from django.test import SimpleTestCase, override_settings

from ai_gateway.routes import knowledge_review_deployment
from knowledge import eval as evaluation
from knowledge.eval.answers import read_json
from knowledge.eval.dataset import SPLITS
from knowledge.eval.review import cases, report, reviews_file
from knowledge.review import REVIEW_VERSION, SUPPORT

BASELINE = Path(evaluation.__file__).parent / 'review-baseline.json'


class RecordedReviewsTests(SimpleTestCase):
    maxDiff = None

    @override_settings(KNOWLEDGE_DAILY_REQUEST_LIMIT=40)
    def test_the_figures_are_the_published_ones(self):
        self.assertEqual(json.loads(json.dumps({split: report(split) for split in SPLITS})), read_json(BASELINE))

    def test_they_are_of_the_reviewer_that_the_app_uses(self):
        reviewer = knowledge_review_deployment()
        for split in SPLITS:
            recorded = read_json(reviews_file(split))
            with self.subTest(split=split):
                self.assertEqual(
                    (recorded['model'], recorded['effort'], recorded['review_version']),
                    (reviewer.model, reviewer.reasoning_effort, REVIEW_VERSION),
                )
                self.assertEqual(set(recorded['items']), {case.id for case in cases(split)})

    def test_every_sentence_has_been_read(self):
        for split in SPLITS:
            for case in cases(split):
                with self.subTest(answer=case.id):
                    self.assertLessEqual(set(case.marks), set(SUPPORT))
