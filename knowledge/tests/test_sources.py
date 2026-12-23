"""Tests de las fuentes, del texto de búsqueda y de las preguntas de la evaluación, sin base."""
from django.test import SimpleTestCase

from intake.privacy import redact
from knowledge.eval.dataset import SPLITS, load_questions
from knowledge.eval.stored import StoredEmbedder
from knowledge.sources import load_passages, parse
from knowledge.text import searchable

HEADER = '---\ntitle: Título: con dos puntos\nkind: ley\nurl: https://example.invalid/#1\nread_on: 2026-12-23\n---\n'


class ParseTests(SimpleTestCase):
    def test_each_section_is_a_passage(self):
        """Cada «## » es un trozo con su sección, su clave y la ruta de títulos"""
        first, second = parse('ley/articulo-1', HEADER + '\n## Uno\n\nTexto uno.\n\n## Dos\n\nTexto dos.\n')

        self.assertEqual((first.key, first.section, first.text), ('ley/articulo-1#1', 'Uno', 'Texto uno.'))
        self.assertEqual((second.key, second.heading), ('ley/articulo-1#2', 'Título: con dos puntos: Dos'))
        self.assertEqual(first.url, 'https://example.invalid/#1')

    def test_a_source_without_sections_is_one_passage(self):
        """Sin secciones, toda la fuente es un trozo"""
        (only,) = parse('ley/articulo-1', HEADER + '\nTexto entero.\n')

        self.assertEqual((only.section, only.heading, only.text), ('', 'Título: con dos puntos', 'Texto entero.'))

    def test_a_bad_source_is_an_error(self):
        """Una fuente sin cabecera, sin enlace, de otro tipo o con una sección vacía no se carga a medias"""
        bad = (
            'Texto sin cabecera',
            HEADER.replace('url: https://example.invalid/#1\n', '') + 'Texto',
            HEADER.replace('kind: ley', 'kind: blog') + 'Texto',
            HEADER + '## Vacía\n',
            HEADER,
        )
        for content in bad:
            with self.subTest(content=content[-30:]), self.assertRaises(ValueError):
                parse('mala', content)

    def test_the_hash_changes_with_the_text(self):
        """El hash del trozo cambia con su texto: así se sabe qué recargar"""
        (one,), (other,) = parse('a', HEADER + 'Uno'), parse('a', HEADER + 'Dos')

        self.assertNotEqual(one.content_hash, other.content_hash)


class CorpusTests(SimpleTestCase):
    def test_every_source_can_be_cited(self):
        """Cada trozo tiene enlace y clave única, y hay de los dos tipos"""
        passages = load_passages()

        self.assertEqual(len({passage.key for passage in passages}), len(passages))
        self.assertEqual({passage.kind for passage in passages}, {'app', 'ley'})
        for passage in passages:
            self.assertTrue(passage.url.startswith(('http://', 'https://')), passage.key)

    def test_the_app_sources_link_to_their_own_file(self):
        """El enlace de un texto de la aplicación lleva a ese mismo fichero"""
        for passage in load_passages():
            if passage.kind == 'app':
                self.assertTrue(passage.url.endswith(f"/knowledge/corpus/{passage.key.split('#')[0]}.md"), passage.key)


class SearchableTests(SimpleTestCase):
    def test_a_question_without_accents_reads_like_one_with_them(self):
        """Con tildes y sin ellas da el mismo texto, y «-ción» conserva la suya"""
        self.assertEqual(searchable('Garantía de la REPARACIÓN'), 'garantia de la reparación')
        self.assertEqual(searchable('garantia de la reparacion'), 'garantia de la reparación')
        self.assertEqual(searchable('año'), 'año')


class QuestionsTests(SimpleTestCase):
    def test_the_questions_point_at_real_passages(self):
        """60 preguntas, mitad y mitad, y cada trozo esperado existe"""
        questions, keys = load_questions(), {passage.key for passage in load_passages()}

        self.assertEqual(len({question.id for question in questions}), 60)
        for split in SPLITS:
            asked = [question for question in questions if question.split == split]
            self.assertEqual((len(asked), sum(question.answerable for question in asked)), (30, 20))
        for question in questions:
            self.assertLessEqual(question.relevant.keys(), keys, question.id)
            if question.answerable:
                self.assertIn(2, question.relevant.values(), question.id)

    def test_the_stored_vectors_match_the_texts(self):
        """Los vectores guardados son los de los textos de hoy (si no, StoredEmbedder da error)"""
        embedder = StoredEmbedder('e5-small')

        for question in load_questions():
            with self.subTest(question.id):
                self.assertEqual(len(embedder.embed_question(redact(question.text)[0])), 1024)
