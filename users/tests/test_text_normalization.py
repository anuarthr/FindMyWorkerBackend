"""
Pruebas de las formas de las palabras (users/services/text_normalization.py).
No usan base de datos.
"""
from django.test import SimpleTestCase

from users.services.text_normalization import (
    index_tokens,
    readable,
    root,
    singularize,
    words_by_root,
)


class SingularizeTests(SimpleTestCase):
    def test_regular_plurals(self):
        cases = {
            "neveras": "nevera",
            "puertas": "puerta",
            "tuberías": "tubería",
            "tubos": "tubo",
            "llaves": "llave",
            "muebles": "mueble",
            "calles": "calle",
            "torres": "torre",
            "garajes": "garaje",
            "paredes": "pared",
            "interruptores": "interruptor",
            "jardines": "jardin",
            "instalaciones": "instalacion",
            "leyes": "ley",
            "luces": "luz",
            "dulces": "dulce",
            "rubíes": "rubí",
            "breakers": "breaker",
        }
        for plural, singular in cases.items():
            with self.subTest(plural=plural):
                self.assertEqual(singularize(plural), singular)

    def test_leaves_singulars_and_short_words(self):
        for word in ("nevera", "pared", "luz", "gas", "mes", "tres", "país"):
            with self.subTest(word=word):
                self.assertEqual(singularize(word), word)

    def test_a_wrong_singular_keeps_the_same_root(self):
        """«aires» queda como «air»: se ve peor, pero casa con «aire» igual."""
        self.assertEqual(singularize("aires"), "air")
        self.assertEqual(root(singularize("aires")), root("aire"))


class RootTests(SimpleTestCase):
    def test_word_forms_share_a_root(self):
        groups = [
            ("nevera", "neveras"),
            ("instalar", "instalación", "instalaciones"),
            ("arreglar", "arreglo"),
            ("cambiar", "cambio"),
            ("cerradura", "cerraduras"),
        ]
        for group in groups:
            with self.subTest(group=group):
                self.assertEqual(len({root(singularize(word)) for word in group}), 1)

    def test_words_typed_without_accents_share_the_root(self):
        """En el celular se escribe sin tildes: «instalacion» tiene que casar con «instalación»."""
        groups = [
            ("instalación", "instalacion", "instalar"),
            ("tubería", "tuberia"),
            ("revisión", "revision"),
            ("baño", "bano"),
            ("eléctrico", "electrico"),
        ]
        for group in groups:
            with self.subTest(group=group):
                self.assertEqual(len({root(word) for word in group}), 1)

    def test_roots_have_no_accents(self):
        """El vectorizador ya no quita las tildes: lo hace root()."""
        for word in ("baño", "césped", "pingüino", "instalación"):
            with self.subTest(word=word):
                self.assertTrue(root(word).isascii())

    def test_index_tokens_drops_one_letter_tokens(self):
        self.assertEqual(index_tokens("instalar cerradura x"), [root("instalar"), root("cerradura")])


class ReadableTests(SimpleTestCase):
    def test_roots_are_shown_as_the_words_they_come_from(self):
        words = words_by_root("instalar cerradura digital")
        term = f"{root('instalación')} {root('cerraduras')}"
        self.assertEqual(readable(term, words), "instalar cerradura")

    def test_unknown_root_is_shown_as_is(self):
        self.assertEqual(readable("xyz", {}), "xyz")
