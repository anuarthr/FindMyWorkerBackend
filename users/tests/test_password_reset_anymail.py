"""
Recuperación de contraseña a través de Anymail.

Render free bloquea la salida por los puertos de SMTP (25, 465 y 587), así que en
producción el correo sale por la API HTTPS del proveedor con un backend de Anymail.
Estos tests usan el backend de pruebas de Anymail, que procesa el mensaje como los
reales pero no lo envía.
"""
import importlib.util
import os
from pathlib import Path
from unittest.mock import patch

from anymail.exceptions import AnymailAPIError
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache, caches
from django.core.mail import EmailMultiAlternatives
from django.test import SimpleTestCase, override_settings
from rest_framework import status
from rest_framework.test import APITestCase

User = get_user_model()

RESET_URL = '/api/auth/password-reset/'


class AnymailSettingsTests(SimpleTestCase):
    """core/settings.py lleva a ANYMAIL las claves del entorno que tienen valor"""

    def _load_settings(self, **env):
        path = Path(settings.BASE_DIR) / 'core' / 'settings.py'
        spec = importlib.util.spec_from_file_location('settings_under_test', path)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, env):
            spec.loader.exec_module(module)
        return module

    def test_only_provider_keys_with_a_value_reach_anymail(self):
        loaded = self._load_settings(
            ANYMAIL_BREVO_API_KEY='clave-de-prueba',
            ANYMAIL_RESEND_API_KEY='',
            EMAIL_TIMEOUT='7',
        )

        self.assertEqual(loaded.ANYMAIL, {'REQUESTS_TIMEOUT': 7, 'BREVO_API_KEY': 'clave-de-prueba'})
        self.assertIn('anymail', loaded.INSTALLED_APPS)


class RejectedByProvider(EmailMultiAlternatives):
    """Mensaje que el backend de pruebas de Anymail trata como rechazado por la API."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.anymail_test_response = AnymailAPIError('El proveedor rechazó la petición')


@override_settings(
    EMAIL_BACKEND='anymail.backends.test.EmailBackend',
    FRONTEND_URL='https://front.example.test',
    DEFAULT_FROM_EMAIL='FindMyWorker <no-reply@example.test>',
)
class PasswordResetThroughAnymailTests(APITestCase):

    def setUp(self):
        # Los límites de este endpoint viven en la caché.
        cache.clear()
        caches['account_limits'].clear()
        self.user = User.objects.create_user(
            email='user@test.com',
            password='oldpass123',
            first_name='Test',
            last_name='User',
        )

    def _post_reset(self):
        return self.client.post(RESET_URL, {'email': 'user@test.com'}, format='json')

    def test_reset_link_goes_through_the_api_backend(self):
        """Anymail recibe destinatario, remitente y las dos versiones con el enlace"""
        response = self._post_reset()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)
        params = mail.outbox[0].anymail_test_params
        self.assertEqual([email.addr_spec for email in params['to']], ['user@test.com'])
        self.assertEqual(params['from'].addr_spec, 'no-reply@example.test')
        self.assertEqual(params['from'].display_name, 'FindMyWorker')
        self.assertIn('https://front.example.test/reset-password?uid=', params['text_body'])
        self.assertIn('https://front.example.test/reset-password?uid=', params['html_body'])

    def test_provider_rejection_keeps_the_generic_answer(self):
        """Si la API del proveedor falla, la respuesta es la de siempre y el error queda en el log"""
        with patch('users.emails.EmailMultiAlternatives', RejectedByProvider), \
                self.assertLogs('users.views.auth_views', level='ERROR') as logs:
            response = self._post_reset()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(set(response.data), {'detail'})
        self.assertIn('AnymailAPIError', '\n'.join(logs.output))

    @override_settings(EMAIL_BACKEND='anymail.backends.brevo.EmailBackend', ANYMAIL={})
    def test_missing_provider_key_fails_before_calling_the_api(self):
        """Sin clave del proveedor no sale ninguna petición: falla la configuración"""
        with patch('requests.Session.request') as http_request, \
                self.assertLogs('users.views.auth_views', level='ERROR') as logs:
            response = self._post_reset()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(set(response.data), {'detail'})
        http_request.assert_not_called()
        output = '\n'.join(logs.output)
        self.assertIn('AnymailConfigurationError', output)
        self.assertIn('BREVO_API_KEY', output)
