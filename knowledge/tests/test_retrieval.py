"""
Tests de la carga, la búsqueda y el endpoint contra PostgreSQL con pgvector.

Los vectores son los guardados de la evaluación (e5-small): sin red y sin modelo.
"""
from io import StringIO
from unittest.mock import patch

from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from knowledge import retrieval
from knowledge.embeddings import EmbeddingError
from knowledge.eval.dataset import load_questions
from knowledge.eval.stored import StoredEmbedder
from knowledge.loading import embed_missing, load_corpus
from knowledge.models import Passage
from knowledge.retrieval import rank, rank_by_words, retrieve
from knowledge.sources import load_passages
from knowledge.throttles import KnowledgeThrottle
from users.models import User

GUARANTEE = '¿Cuánto dura la garantía de una reparación?'
# Los ejemplos que enseña la web, con el pasaje que los contesta.
WEB_EXAMPLES = {
    '¿Cuántos meses dura la garantía de una reparación?': 'ley-1480/articulo-08#3',
    '¿Me cobran si cancelo una orden?': 'findmyworker/cancelar#1',
    '¿Qué significa que un trabajador esté verificado?': 'findmyworker/verificacion#1',
    '¿Cómo se calcula el precio de una orden?': 'findmyworker/precio#1',
    '¿Puedo corregir las horas que ya registré?': 'findmyworker/horas#3',
    '¿Quién puede dejarme una reseña?': 'findmyworker/resenas#1',
}
OFF = override_settings(CLOUDFLARE_ACCOUNT_ID='', CLOUDFLARE_API_TOKEN='')


class RecordingEmbedder:
    """Guarda lo que le preguntan y contesta con un vector, o falla."""

    model = 'prueba'

    def __init__(self, fails=False):
        self.fails, self.asked = fails, []

    def embed_question(self, text):
        self.asked.append(text)
        if self.fails:
            raise EmbeddingError('HTTP 429')
        return [1.0] + [0.0] * 1023


@OFF
class LoadTests(TestCase):
    def test_loads_every_passage_once(self):
        """La primera carga copia todas las fuentes y la segunda no escribe nada"""
        first, second = load_corpus(), load_corpus()

        self.assertEqual((first.total, first.written), (len(load_passages()),) * 2)
        self.assertEqual((second.written, second.removed), (0, 0))
        self.assertEqual(Passage.objects.count(), first.total)
        self.assertFalse(Passage.objects.filter(search=None).exists())

    def test_a_changed_text_loses_its_vector_and_a_gone_one_is_deleted(self):
        """Solo se reescribe lo que cambió, sin su vector, y se borra lo que ya no está"""
        load_corpus()
        embed_missing(StoredEmbedder('e5-small'))
        changed = Passage.objects.first()
        Passage.objects.filter(pk=changed.pk).update(content_hash='otro')
        Passage.objects.create(
            key='vieja#1', kind='ley', title='t', text='t', url='https://example.invalid', read_on='2026-12-23',
            content_hash='x',
        )

        loaded = load_corpus()

        self.assertEqual((loaded.written, loaded.removed), (1, 1))
        self.assertEqual(list(Passage.objects.filter(embedding=None)), [changed])
        self.assertEqual(embed_missing(StoredEmbedder('e5-small')), 1)

    def test_an_empty_corpus_deletes_nothing(self):
        """Si la imagen llegara sin las fuentes, es un error y la tabla se queda como estaba"""
        load_corpus()
        with patch('knowledge.loading.load_passages', return_value=[]), self.assertRaises(ValueError):
            load_corpus()
        self.assertTrue(Passage.objects.exists())

    def test_the_command_says_when_the_vectors_failed(self):
        """Con el proveedor caído los trozos quedan cargados y el comando lo dice"""
        class Down:
            model = 'prueba'

            def embed_passages(self, texts):
                raise EmbeddingError('HTTP 500')

        with patch('knowledge.management.commands.load_knowledge.get_embedder', return_value=Down()), \
                self.assertRaisesMessage(CommandError, 'HTTP 500'):
            call_command('load_knowledge', stdout=StringIO())
        self.assertTrue(Passage.objects.exists())


@OFF
class RetrieveTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        load_corpus()

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_the_accents_do_not_matter(self):
        """La misma lista con tildes y sin ellas"""
        self.assertEqual(rank_by_words(GUARANTEE), rank_by_words('cuanto dura la garantia de una reparacion'))

    def test_what_a_question_holds_is_text(self):
        """Comillas, barras y operadores de tsquery no rompen la consulta ni la cambian"""
        for question in ("garantía' | 'x", "a\\b & !c <-> (d", "'; DROP TABLE knowledge_passage; --", '¿¿??', '\\'):
            with self.subTest(question):
                rank_by_words(question)
        self.assertEqual(rank_by_words('¿y a la de?'), [])

    def test_answers_with_literal_passages(self):
        """Lo que devuelve es el texto de la fuente, hasta el límite pedido"""
        found = retrieve(GUARANTEE, limit=3)

        self.assertTrue(found.answered)
        self.assertEqual((found.mode, len(found.passages)), ('words', 3))
        texts = {passage.key: passage.text for passage in load_passages()}
        for passage in found.passages:
            self.assertEqual(passage.text, texts[passage.key])

    def test_the_examples_of_the_web_are_answered(self):
        """Cada ejemplo se contesta, con su pasaje entre los dos primeros"""
        for question, expected in WEB_EXAMPLES.items():
            with self.subTest(question):
                found = retrieve(question)
                self.assertTrue(found.answered)
                self.assertIn(expected, [passage.key for passage in found.passages[:2]])

    def test_a_word_the_sources_do_not_use_is_not_found(self):
        """Límite conocido: «arreglo» no es «reparación» para la búsqueda por palabras. Si se añaden sinónimos, cambia"""
        self.assertFalse(retrieve('¿Cuánto dura la garantía de un arreglo?').answered)

    def test_says_when_it_is_not_there(self):
        """Una pregunta ajena a las fuentes no trae trozos"""
        found = retrieve('receta de arepas con queso costeño')

        self.assertEqual((found.answered, found.passages), (False, []))

    def test_joins_words_and_vectors(self):
        """Con vectores, pgvector pone primero el trozo más parecido y el modo es híbrido"""
        embedder = StoredEmbedder('e5-small')
        embed_missing(embedder)
        question = next(question for question in load_questions() if question.id == 'q01')

        ranking = rank(question.text, embedder)

        expected = max(
            load_passages(), key=lambda passage: sum(
                a * b for a, b in zip(
                    embedder.embed_question(question.text), embedder.embed_passages([passage.text_to_embed])[0],
                )
            ),
        )
        self.assertEqual(ranking.vectors[0][0], expected.key)
        self.assertGreater(ranking.vectors[0][1], ranking.vectors[-1][1])
        self.assertEqual(ranking.mode, 'hybrid')

    def test_a_measured_model_decides_with_its_cosine(self):
        """El mínimo de coseno manda solo para el modelo que lo tiene"""
        embedder = StoredEmbedder('e5-small')
        embed_missing(embedder)
        question = load_questions()[0].text

        for minimum, answered in ((0.1, True), (0.999, False)):
            with self.subTest(minimum), patch.dict(retrieval.MIN_COSINE, {embedder.model: minimum}):
                self.assertEqual(retrieve(question, embedder=embedder).answered, answered)

    def test_the_provider_does_not_get_personal_data(self):
        """El teléfono sale de la pregunta antes de llegar al proveedor"""
        embedder = RecordingEmbedder()

        retrieve('Mi número es 3001234567, ¿cuánto dura la garantía?', embedder=embedder)

        self.assertEqual(embedder.asked, ['Mi número es [teléfono], ¿cuánto dura la garantía?'])

    def test_a_failing_provider_leaves_the_words_and_a_rest(self):
        """Si el proveedor falla contestan las palabras, y no se le pregunta otra vez enseguida"""
        embedder = RecordingEmbedder(fails=True)

        with self.assertLogs('knowledge.retrieval', 'WARNING') as logs:
            first = retrieve(GUARANTEE, embedder=embedder)
        second = retrieve(GUARANTEE, embedder=embedder)

        self.assertEqual((first.mode, first.answered, second.mode), ('words', True, 'words'))
        self.assertEqual(len(embedder.asked), 1)
        self.assertNotIn('garantía', ' '.join(logs.output))

    def test_the_vectors_of_another_model_are_not_compared(self):
        """Los vectores guardados son de e5: con otro modelo no hay lista de vectores"""
        embed_missing(StoredEmbedder('e5-small'))

        self.assertEqual(rank(GUARANTEE, RecordingEmbedder()).vectors, [])

    def test_the_extension_is_installed(self):
        """La migración dejó pgvector en la base"""
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_extension WHERE extname = 'vector'")
            self.assertEqual(cursor.fetchone()[0], 1)


@OFF
class KnowledgeViewTests(TestCase):
    URL = '/api/knowledge/'

    @classmethod
    def setUpTestData(cls):
        load_corpus()
        cls.user = User.objects.create_user(email='pregunta@example.invalid', password='solo-para-esta-prueba')

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def ask(self, question):
        return self.client.post(self.URL, {'question': question}, format='json')

    def test_needs_a_session(self):
        """Sin sesión, 401"""
        self.assertEqual(APIClient().post(self.URL, {'question': GUARANTEE}, format='json').status_code, 401)

    def test_returns_the_passages_with_their_source(self):
        """Cada trozo trae título, texto, enlace y fecha de lectura, con el aviso"""
        response = self.ask(GUARANTEE)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['answered'])
        self.assertIn('no asesoría legal', response.data['notice'])
        self.assertLessEqual(len(response.data['passages']), 5)
        self.assertEqual(
            set(response.data['passages'][0]), {'key', 'kind', 'title', 'section', 'text', 'url', 'read_on'},
        )

    def test_says_it_does_not_find_it(self):
        """Fuera de las fuentes: sin trozos y con el mensaje"""
        response = self.ask('receta de arepas con queso costeño')

        self.assertEqual((response.data['answered'], response.data['passages']), (False, []))
        self.assertEqual(response.data['message'], 'No lo encuentro en las fuentes.')

    def test_rejects_an_empty_or_a_very_long_question(self):
        """Menos de 5 letras o más de 500, 400"""
        for question in ('', 'hola', 'a' * 501):
            with self.subTest(len(question)):
                self.assertEqual(self.ask(question).status_code, 400)

    def test_has_a_limit_of_use(self):
        """Pasado el límite por minuto, 429"""
        with patch.object(KnowledgeThrottle, 'rate', '1/min'):
            self.assertEqual([self.ask(GUARANTEE).status_code for _ in range(2)], [200, 429])
