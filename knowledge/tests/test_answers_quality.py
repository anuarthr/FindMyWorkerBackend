"""
Las respuestas grabadas del modelo, pasadas otra vez por las comprobaciones de hoy (sin red ni base).

Si cambian las instrucciones, un texto de las fuentes o lo que da la búsqueda, las respuestas
grabadas ya no valen: evaluate_answers --ask pide otras, y hay que volver a leerlas. Si cambian
las comprobaciones a propósito, actualiza answers-baseline.json y docs/KNOWLEDGE_RAG.md.
"""
import json
from pathlib import Path

from django.test import SimpleTestCase, override_settings

from knowledge import eval as evaluation
from knowledge.eval.answers import (
    ANSWER_SPLITS, ANSWERS_FILE, LABELS_FILE, SUPPORT, answers_file, body_of, fingerprint, questions_to_ask, read_json,
    report,
)
from knowledge.writing import PROMPT_VERSION

BASELINE = Path(evaluation.__file__).parent / 'answers-baseline.json'


class RecordedAnswersTests(SimpleTestCase):

    @override_settings(KNOWLEDGE_DAILY_REQUEST_LIMIT=40)
    def test_the_figures_are_the_published_ones(self):
        self.assertEqual(json.loads(json.dumps(report())), read_json(BASELINE))

    def test_every_question_has_an_answer_to_the_request_of_today(self):
        for split in ANSWER_SPLITS:
            recorded, questions = read_json(answers_file(split)), questions_to_ask(split)
            self.assertEqual(recorded['prompt_version'], PROMPT_VERSION)
            self.assertEqual(set(recorded['items']), {question.id for question in questions})
            for question in questions:
                with self.subTest(question=question.id):
                    self.assertEqual(recorded['items'][question.id]['fingerprint'], fingerprint(body_of(question)))

    def test_every_sentence_has_been_read(self):
        """Una etiqueta por cada frase que escribió el modelo, también las que el código descartó"""
        items, labels = read_json(ANSWERS_FILE)['items'], read_json(LABELS_FILE)['questions']
        for key, item in items.items():
            data = json.loads(item['content'])
            with self.subTest(question=key):
                written = data['sentences'] if data['answerable'] else []
                self.assertEqual(len(labels.get(key, {}).get('support', [])), len(written))
                self.assertLessEqual(set(labels.get(key, {}).get('support', [])), set(SUPPORT))
