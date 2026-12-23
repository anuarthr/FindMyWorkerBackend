"""Tests del cliente de Cloudflare, con la red simulada."""
import json
import urllib.error
from io import BytesIO
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from knowledge.embeddings import BATCH, CloudflareEmbedder, EmbeddingError, get_embedder

VECTOR = [1.0] + [0.0] * 1023


def answer(*vectors, order=None):
    rows = [{'index': i, 'embedding': vector} for i, vector in enumerate(vectors)]
    return BytesIO(json.dumps({'data': rows if order is None else [rows[i] for i in order]}).encode())


class CloudflareEmbedderTests(SimpleTestCase):
    def setUp(self):
        self.embedder = CloudflareEmbedder('cuenta', 'clave-de-prueba', timeout=3)
        patcher = patch('knowledge.embeddings.urllib.request.urlopen')
        self.urlopen = patcher.start()
        self.addCleanup(patcher.stop)

    def test_asks_the_account_for_the_model(self):
        """La dirección lleva la cuenta, la cabecera la clave y el cuerpo el modelo y el texto"""
        self.urlopen.return_value = answer(VECTOR)

        self.assertEqual(self.embedder.embed_question('hola'), VECTOR)

        (request,), options = self.urlopen.call_args
        self.assertEqual(
            request.full_url, 'https://api.cloudflare.com/client/v4/accounts/cuenta/ai/v1/embeddings',
        )
        self.assertEqual(request.get_header('Authorization'), 'Bearer clave-de-prueba')
        self.assertEqual(json.loads(request.data), {'model': '@cf/baai/bge-m3', 'input': ['hola']})
        self.assertEqual(options['timeout'], 3)

    def test_keeps_the_order_of_the_texts(self):
        """Los vectores vuelven en el orden pedido aunque la respuesta venga en otro"""
        other = [0.0, 1.0] + [0.0] * 1022
        self.urlopen.return_value = answer(VECTOR, other, order=[1, 0])

        self.assertEqual(self.embedder.embed_passages(['a', 'b']), [VECTOR, other])

    def test_asks_in_batches(self):
        """Muchos trozos van en varias llamadas"""
        self.urlopen.side_effect = [answer(*[VECTOR] * BATCH), answer(VECTOR)]

        self.assertEqual(len(self.embedder.embed_passages(['texto'] * (BATCH + 1))), BATCH + 1)

    def test_every_failure_is_an_embedding_error_without_the_text(self):
        """Red, HTTP, JSON o vectores que no valen: EmbeddingError, sin el texto ni la clave"""
        failures = {
            'http': urllib.error.HTTPError('https://x', 429, 'límite', {}, None),
            'red': urllib.error.URLError('sin red'),
            'tiempo': TimeoutError(),
        }
        bodies = {
            'no es json': BytesIO(b'<html>'),
            'otra forma': BytesIO(b'{"result": []}'),
            'faltan vectores': answer(),
            'otro tamano': answer([1.0, 2.0]),
            'ceros': answer([0.0] * 1024),
            'nan': answer([float('nan')] * 1024),
        }
        for name, effect in {**failures, **{key: [body] for key, body in bodies.items()}}.items():
            with self.subTest(name):
                self.urlopen.side_effect = effect
                with self.assertRaises(EmbeddingError) as caught:
                    self.embedder.embed_question('mi pregunta secreta')
                self.assertNotIn('secreta', str(caught.exception))
                self.assertNotIn('clave-de-prueba', str(caught.exception))

    def test_off_until_both_settings_have_a_value(self):
        """Sin la cuenta o sin la clave no hay proveedor"""
        for account, token, on in (('', '', False), ('a', '', False), ('', 'b', False), ('a', 'b', True)):
            with self.subTest(account=account, token=token), \
                    override_settings(CLOUDFLARE_ACCOUNT_ID=account, CLOUDFLARE_API_TOKEN=token):
                self.assertEqual(get_embedder() is not None, on)
