"""Las reglas de palabras clave: la respuesta cuando el modelo no puede contestar."""
from django.test import SimpleTestCase

from intake.rules import interpret_with_rules
from intake.schema import validate


class RulesTests(SimpleTestCase):

    def test_trade_from_the_search_engine_detection(self):
        cases = {
            'Necesito un plomero': 'PLUMBER',
            'hay una fuga en la tuberia': 'PLUMBER',
            'Busco electricista para la casa': 'ELECTRICIAN',
            'quiero pintar la casa': 'PAINTER',
            'un mueble de madera': 'CARPENTER',
            'el muro del patio tiene grietas': 'MASON',
            'el aire acondicionado no enfría': 'OTHER',
            # Whole words: «centrifuga» does not contain the plumber's «fuga».
            'la lavadora no centrifuga': 'OTHER',
        }
        for text, profession in cases.items():
            with self.subTest(text=text):
                self.assertEqual(interpret_with_rules(text)['profession'], profession)

    def test_urgency_words(self):
        cases = {
            'es urgente, se dañó el baño': 'URGENT',
            'se inundó la cocina': 'URGENT',
            'no es urgente, cuando puedan': 'FLEXIBLE',
            'quiero una cotización': 'FLEXIBLE',
            'se dañó la ducha': 'SOON',
        }
        for text, urgency in cases.items():
            with self.subTest(text=text):
                self.assertEqual(interpret_with_rules(text)['urgency'], urgency)

    def test_any_text_is_a_request_and_passes_validation(self):
        request = validate(interpret_with_rules('Hola, buenas tardes'))
        self.assertTrue(request['in_scope'])
        self.assertEqual(request['search_query'], 'Hola, buenas tardes')
        self.assertEqual(request['questions'], [])

    def test_a_blank_text_is_not(self):
        self.assertFalse(validate(interpret_with_rules('   '))['in_scope'])
