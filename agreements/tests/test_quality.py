"""
Las cifras publicadas, otra vez desde el principio (sin red ni base): los chats inventados pasan por
las reglas de hoy, y las respuestas grabadas del modelo, por las comprobaciones de hoy.

Si cambian las instrucciones, el tapado o la forma de escribir el chat, las respuestas grabadas ya no
valen y hay que pedir otras: evaluate_agreements --ask. Si cambian las reglas o las comprobaciones a
propósito, `evaluate_agreements --save` escribe la tabla nueva; actualiza docs/CHAT_AGREEMENTS.md.
"""
import json

from django.test import SimpleTestCase, override_settings

from agreements.eval.dataset import SPLITS
from agreements.eval.measure import baseline_file, figures, read_json


@override_settings(CHAT_AGREEMENTS_DAILY_REQUEST_LIMIT=40)
class QualityTests(SimpleTestCase):

    def test_the_figures_are_the_published_ones(self):
        published = {split: read_json(baseline_file(split)) for split in SPLITS if baseline_file(split).exists()}
        self.assertIn('dev', published)
        for split, table in published.items():
            with self.subTest(split=split):
                self.assertEqual(json.loads(json.dumps(figures(split))), table)
