"""
Pruebas de los nombres de cada oficio (users/services/trade_names.py). No usan base de datos.
"""
from django.conf import settings
from django.test import SimpleTestCase
from django.utils import translation

from users.models import WorkerProfile
from users.services.trade_detection import THING_WORDS, TRADE_WORDS
from users.services.trade_names import trades_named


class TradesNamedTests(SimpleTestCase):

    def assertNames(self, cases):
        for words, professions in cases.items():
            for word in words.split():
                with self.subTest(word=word):
                    self.assertEqual(trades_named(word), professions)

    def test_every_letter_of_the_name_on_the_card(self):
        # La caja pide la lista con cada letra: el oficio no puede desaparecer a medio escribir.
        for language, _ in settings.LANGUAGES:
            with translation.override(language):
                labels = [(code, str(label)) for code, label in WorkerProfile.ProfessionChoices.choices]
            for code, label in labels:
                for end in range(1, len(label) + 1):
                    with self.subTest(written=label[:end]):
                        self.assertIn(code, trades_named(label[:end]))

    def test_every_word_the_search_knows_for_a_trade(self):
        for code, names in TRADE_WORDS.items():
            if code != 'OTHER':
                self.assertNames({name: {code} for name in names if ' ' not in name})

    def test_gender_number_accents_and_capitals(self):
        self.assertNames({
            'plomeros plomera Plomeras PLOMERIA plumbers': {'PLUMBER'},
            'electricistas electrica eléctricos electricians': {'ELECTRICIAN'},
            'albanil albañiles albanileria maestros obras masons bricklayers': {'MASON'},
            'pintora pintores painters': {'PAINTER'},
            'carpintera carpinterías carpenters': {'CARPENTER'},
        })

    def test_the_trade_in_english(self):
        self.assertNames({
            'plumbing plumbi': {'PLUMBER'},
            'electrical electric': {'ELECTRICIAN'},
            'masonry builder': {'MASON'},
            'painting': {'PAINTER'},
            'carpentry': {'CARPENTER'},
        })

    def test_a_surname_is_not_a_trade(self):
        self.assertNames({'Maestre Pintado Fontana Romero Peñaranda': set()})

    def test_things_do_not_name_the_trade_that_fixes_them(self):
        for things in THING_WORDS.values():
            self.assertNames({thing: set() for thing in things if ' ' not in thing})

    def test_trades_without_their_own_code_name_none(self):
        self.assertNames({'cerrajero cerrajería jardinero jardinería fumigación': set()})

    def test_text_without_letters_names_none(self):
        # «24» se queda en nada, y todo nombre empieza por nada.
        self.assertEqual([trades_named(word) for word in ('', '24', '...')], [set(), set(), set()])
