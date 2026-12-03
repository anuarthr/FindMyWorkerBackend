"""Tests de la comprobación de salud pública (GET /api/health/)."""
from unittest.mock import patch

from django.db import OperationalError
from django.test import TestCase

HEALTH_URL = '/api/health/'


class HealthEndpointTests(TestCase):

    def test_ok_when_the_database_answers(self):
        response = self.client.get(HEALTH_URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok', 'database': 'ok'})
        self.assertIn('no-cache', response['Cache-Control'])

    def test_503_when_the_database_does_not_answer(self):
        with patch('core.health.connection') as connection, \
                self.assertLogs('core.health', level='ERROR'):
            connection.cursor.side_effect = OperationalError('base pausada')
            response = self.client.get(HEALTH_URL)

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'status': 'error', 'database': 'unreachable'})

    def test_needs_no_session_and_only_reads(self):
        """Sin sesión responde a GET y HEAD; cualquier escritura da 405"""
        self.assertEqual(self.client.head(HEALTH_URL).status_code, 200)
        self.assertEqual(self.client.post(HEALTH_URL).status_code, 405)
