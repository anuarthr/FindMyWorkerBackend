"""
Pruebas de la detección del oficio (users/services/trade_detection.py) y de dónde la usa
el motor. No usan base de datos.
"""
from unittest import mock

from django.test import SimpleTestCase

from users.services import RecommendationEngine
from users.services.spelling import SpellingCorrector
from users.services.text_normalization import root
from users.services.trade_detection import (
    THING_WORDS,
    TRADE_WORDS,
    _words,
    detect_profession,
    vocabulary,
)


class DetectProfessionTests(SimpleTestCase):

    def assertDetects(self, cases):
        for text, profession in cases.items():
            with self.subTest(text=text):
                self.assertEqual(detect_profession(text), profession)

    def test_words_count_only_when_whole(self):
        self.assertDetects({
            'la lavadora no centrifuga': None,  # «fuga» dentro de «centrifuga»
            'avalúo de un inmueble': None,  # «mueble» dentro de «inmueble»
            'hay una fuga en el patio': 'PLUMBER',
        })

    def test_plurals_and_missing_accents(self):
        self.assertDetects({
            'se quemaron dos breakers': 'ELECTRICIAN',
            'goteras en la sala': 'MASON',
            'cambiar las bisagras': 'CARPENTER',
            'tuberias rotas': 'PLUMBER',
            'el panete se esta cayendo': 'MASON',
            'un closet para el cuarto': 'CARPENTER',
        })

    def test_every_form_of_a_trade_word(self):
        self.assertDetects({
            'las rejas hay que pintarlas': 'PAINTER',
            'la mesa quedó mal barnizada': 'PAINTER',
            'una falla eléctrica': 'ELECTRICIAN',
            'busco plomeros': 'PLUMBER',
        })

    def test_things_are_not_cut_to_their_root(self):
        # Si «calentador» contara como «calentar», empataría con el enchufe.
        self.assertDetects({
            'se está calentando el enchufe': 'ELECTRICIAN',
            'el calentador no prende': 'PLUMBER',
        })

    def test_the_trade_weighs_more_than_the_things(self):
        # El mueble y la madera son de carpintero, pero lo que se pide es barnizar.
        self.assertDetects({'barnizar un mueble de madera': 'PAINTER'})

    def test_a_tie_is_broken_only_among_the_tied_trades(self):
        self.assertDetects({
            'plomero o electricista para el lavaplatos': 'PLUMBER',
            'plomero o electricista': None,
            'el enchufe de la ducha echa chispas': 'ELECTRICIAN',
            'se fue la luz y hay una gotera': None,
        })

    def test_expressions_count_when_their_words_are_together(self):
        self.assertDetects({
            'instalar el polo a tierra': 'ELECTRICIAN',
            'falta el polo tierra': 'ELECTRICIAN',
            'sembrar en la tierra': None,
            'cambiar la llave de paso': 'PLUMBER',
            'se me perdió la llave': None,
            'cielo raso para la sala': 'MASON',
        })

    def test_other_trades_detect_none(self):
        # La puerta sola sería de carpintero; la chapa es de cerrajero.
        self.assertDetects({
            'cambiar la chapa de la puerta': None,
            'recargar el gas del aire': None,
            'cerrajero urgente': None,
        })

    def test_text_without_a_trade(self):
        self.assertDetects({'': None, 'hola, buenas tardes': None, '300 000 0000': None})


class TradeVocabularyTests(SimpleTestCase):

    def test_every_keyword_keeps_some_word(self):
        # Una palabra clave hecha solo de conectores casaría con cualquier texto.
        for table in (TRADE_WORDS, THING_WORDS):
            for keywords in table.values():
                for keyword in keywords:
                    with self.subTest(keyword=keyword):
                        self.assertTrue(_words(keyword))

    def test_no_keyword_counts_for_two_trades(self):
        tables = (
            (TRADE_WORDS, lambda keyword: tuple(root(word) for word in _words(keyword))),
            (THING_WORDS, _words),
        )
        for table, normalize in tables:
            owner = {}
            for profession, keywords in table.items():
                for keyword in keywords:
                    key = normalize(keyword)
                    with self.subTest(keyword=keyword):
                        self.assertIn(owner.setdefault(key, profession), (profession,))

    def test_vocabulary_splits_expressions(self):
        words = vocabulary()
        self.assertIn('polo', words)
        self.assertIn('lavaplatos', words)
        self.assertNotIn('polo a tierra', words)


class EngineReadsTheWrittenQueryTests(SimpleTestCase):
    """
    El motor busca el oficio en lo que escribió la persona, ya corregido, y no en la
    consulta preprocesada, que trae sinónimos para TF-IDF.
    """

    def setUp(self):
        self.engine = RecommendationEngine()
        self.engine.vectorizer = object()  # como si estuviera entrenado: ni entrena ni lee la base
        self.engine.spelling = None

    def detected(self, query, strategy, method):
        with mock.patch.object(RecommendationEngine, method, return_value=[]) as called:
            self.engine.get_recommendations(query, strategy=strategy)
        return called.call_args.args[3]

    def test_synonyms_do_not_decide_the_trade(self):
        query = 'arreglar la puerta del baño'
        # «baño» trae «sanitario» e «inodoro», que son de plomero.
        self.assertIn('sanitario', self.engine.preprocess_text(query))
        for strategy, method in (('hybrid', '_strategy_hybrid'), ('fallback', '_strategy_fallback')):
            with self.subTest(strategy=strategy):
                self.assertEqual(self.detected(query, strategy, method), 'CARPENTER')

    def test_the_trade_is_read_after_correcting_spelling(self):
        self.assertIsNone(self.detected('electrisista urgente', 'hybrid', '_strategy_hybrid'))
        self.engine.spelling = SpellingCorrector(['electricista instalación cableado'])
        self.assertEqual(self.detected('electrisista urgente', 'hybrid', '_strategy_hybrid'), 'ELECTRICIAN')
