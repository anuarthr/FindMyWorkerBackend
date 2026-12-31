"""
El texto que explica cada resultado de la búsqueda, el que enseña la tarjeta del
frontend. No usa base de datos: lo que devuelve la API, en test_recommendation_engine.py.
"""
from django.test import SimpleTestCase
from django.utils import translation

from users.services.recommendation_presenter import RecommendationPresenter


class ExplanationTextTests(SimpleTestCase):

    def text(self, percentage=49.2, **explanation):
        return RecommendationPresenter._build_explanation(
            {'relevance_percentage': percentage, 'explanation': explanation}
        )

    def test_the_words_in_common_go_before_the_trade(self):
        text = self.text(
            86.9, matched_keywords=['fuga', 'agua'], score_breakdown={'profession_boost': 0.3}, distance_km=2.5,
        )
        self.assertEqual(text, '87% relevante - coincide con: fuga, agua - a 2.5km')

    def test_without_a_word_in_common_it_says_the_trade(self):
        text = self.text(matched_keywords=[], score_breakdown={'profession_boost': 0.3}, distance_km=2.5)
        self.assertEqual(text, '49% relevante - coincide por su oficio - a 2.5km')

    def test_it_only_says_the_trade_when_it_counted(self):
        self.assertEqual(self.text(matched_keywords=[], score_breakdown={'profession_boost': 0.0}), '49% relevante')
        # El fallback no lleva score_breakdown.
        self.assertEqual(self.text(90.0, method='Geolocalización + Rating'), '90% relevante')

    def test_in_english(self):
        with translation.override('en'):
            text = self.text(86.9, matched_keywords=['fuga', 'agua'], distance_km=2.5)
            self.assertEqual(text, '87% relevant - matches on: fuga, agua - 2.5km away')
            self.assertEqual(self.text(score_breakdown={'profession_boost': 0.3}), '49% relevant - matches by trade')
