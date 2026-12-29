"""
Las cifras publicadas, otra vez desde el principio (sin red ni base): los chats inventados pasan por
las reglas de hoy, y las respuestas grabadas del modelo, por las comprobaciones de hoy.

Si cambian las instrucciones, el tapado o la forma de escribir el chat, las respuestas grabadas ya no
valen y hay que pedir otras: evaluate_agreements --ask. Si cambian las reglas o las comprobaciones a
propósito, `evaluate_agreements --save` escribe la tabla nueva; actualiza docs/CHAT_AGREEMENTS.md.
"""
import json

from django.test import SimpleTestCase, override_settings

from agreements.eval.dataset import SPLITS, load_chats
from agreements.eval.measure import ANSWERS_FILE, baseline_file, figures, read_json
from ai_gateway.catalog import find
from ai_gateway.routes import AGREEMENTS_MODEL


@override_settings(CHAT_AGREEMENTS_DAILY_REQUEST_LIMIT=40)
class QualityTests(SimpleTestCase):

    def test_the_figures_are_the_published_ones(self):
        for split in SPLITS:
            with self.subTest(split=split):
                self.assertEqual(json.loads(json.dumps(figures(split))), read_json(baseline_file(split)))

    def test_the_answers_are_of_the_model_that_the_app_asks(self):
        recorded = read_json(ANSWERS_FILE)
        self.assertEqual(recorded['model'], find(AGREEMENTS_MODEL).model)
        # De test, todas: es la cifra que se publica.
        self.assertLessEqual({chat.id for chat in load_chats('test')}, set(recorded['items']))
