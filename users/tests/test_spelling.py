"""
Pruebas del corrector de faltas de ortografía (users/services/spelling.py).
No usan base de datos.
"""
import pickle

from django.test import SimpleTestCase

from users.services.spelling import SpellingCorrector, edit_distance, phonetic_key

# Biografías ya preprocesadas, como las guarda el motor (en singular y sin stopwords).
DOCUMENTS = [
    "electricista certificado instalación tomacorriente cableado breaker",
    "plomero destape lavaplatos lavado tanque agua fuga tubería",
    "pintor pintura fachada barnizar mueble humedad moho",
    "albañil construcción muro pañete arreglo baño",
]


class PhoneticKeyTests(SimpleTestCase):
    def test_words_that_sound_the_same_share_the_key(self):
        pairs = {
            "electrisista": "electricista",
            "labar": "lavar",
            "yave": "llave",
            "ueco": "hueco",
            "jeneral": "general",
            "aregla": "arregla",
            "tuberia": "tubería",
            "cosina": "cocina",
        }
        for typo, word in pairs.items():
            with self.subTest(typo=typo):
                self.assertEqual(phonetic_key(typo), phonetic_key(word))

    def test_words_that_sound_different_keep_different_keys(self):
        pairs = {"casa": "cama", "gerra": "guerra", "teko": "techo", "pintar": "pintor"}
        for one, other in pairs.items():
            with self.subTest(word=one):
                self.assertNotEqual(phonetic_key(one), phonetic_key(other))


class EditDistanceTests(SimpleTestCase):
    def test_counts_deletions_insertions_changes_and_transpositions(self):
        cases = [
            ("plomero", "plomero", 0),
            ("pintr", "pintor", 1),
            ("pintorr", "pintor", 1),
            ("pinter", "pintor", 1),
            ("compleot", "completo", 1),
            ("electrrisista", "electricista", 2),
        ]
        for a, b, distance in cases:
            with self.subTest(a=a, b=b):
                self.assertEqual(edit_distance(a, b, max_distance=2), distance)

    def test_stops_counting_past_the_limit(self):
        self.assertEqual(edit_distance("pizza", "plomero", max_distance=1), 2)


class SpellingCorrectorTests(SimpleTestCase):
    def setUp(self):
        self.corrector = SpellingCorrector(DOCUMENTS, extra_words=["fontanero", "luz"])

    def test_known_words_are_left_alone(self):
        # «instalar» no sale en las biografías, pero sí su raíz («instalación»).
        text = "Electricista para instalar un tomacorriente"
        self.assertEqual(
            self.corrector.correct(text),
            ("electricista para instalar un tomacorriente", {}),
        )

    def test_words_that_sound_like_a_known_word(self):
        cases = {
            "electrisista": "electricista",
            "tuveria": "tubería",
            "barnisar": "barnizar",
            "fontanerro": "fontanero",
        }
        for typo, word in cases.items():
            with self.subTest(typo=typo):
                self.assertEqual(self.corrector.correct_word(typo), word)

    def test_words_a_few_edits_away_from_a_known_word(self):
        cases = {
            "plomeor": "plomero",  # trasposición
            "tomacorinte": "tomacorriente",  # dos letras de menos en una palabra larga
        }
        for typo, word in cases.items():
            with self.subTest(typo=typo):
                self.assertEqual(self.corrector.correct_word(typo), word)

    def test_forms_whose_root_is_in_the_index(self):
        # Ni «lavar» ni «barnizado» salen en las biografías, pero sí «lavado» y
        # «barnizar».
        cases = {
            "labar": "lavar",  # suena igual
            "barnziado": "barnizado",  # trasposición
        }
        for typo, word in cases.items():
            with self.subTest(typo=typo):
                self.assertEqual(self.corrector.correct_word(typo), word)

    def test_invented_forms_that_change_the_sound_are_not_used(self):
        # «moher» tendría la raíz de «moho», pero cambia la «b» por una «h».
        self.assertEqual(self.corrector.correct_word("mober"), "mober")

    def test_words_far_from_the_vocabulary_are_left_alone(self):
        for word in ("pizza", "veterinario", "divorcio", "matemáticas"):
            with self.subTest(word=word):
                self.assertEqual(self.corrector.correct_word(word), word)

    def test_short_words_and_stopwords_are_left_alone(self):
        self.assertEqual(self.corrector.correct_word("lus"), "lus")
        corrector = SpellingCorrector(DOCUMENTS, stopwords={"tubarias"})
        self.assertEqual(corrector.correct_word("tubarias"), "tubarias")
        self.assertEqual(self.corrector.correct_word("tubarias"), "tubería")

    def test_correct_returns_the_text_and_the_corrections(self):
        self.assertEqual(
            self.corrector.correct("¡Electrisista, YA! Para el tomacorrinte"),
            (
                "electricista ya para el tomacorriente",
                {"electrisista": "electricista", "tomacorrinte": "tomacorriente"},
            ),
        )

    def test_survives_the_cache(self):
        # El motor lo guarda en la caché con el modelo, que usa pickle.
        restored = pickle.loads(pickle.dumps(self.corrector))
        self.assertEqual(restored.correct_word("electrisista"), "electricista")
        self.assertEqual(restored.correct_word("labar"), "lavar")
