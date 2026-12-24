"""
Tests de sesiones revocables (lista negra de refresh tokens).

Cubre:
- Un refresh token rotado no se puede reutilizar
- POST /api/auth/logout/ revoca el refresh token
- Cambiar o recuperar la contraseña revoca las sesiones abiertas
- Editar otros datos del usuario no cierra sesiones
"""
from django.contrib.auth import get_user_model
from django.core.cache import cache, caches
from rest_framework import status
from rest_framework.test import APITestCase

User = get_user_model()

LOGIN_URL = '/api/auth/login/'
REFRESH_URL = '/api/auth/refresh/'
LOGOUT_URL = '/api/auth/logout/'
PASSWORD = 'ClaveSegura123'


class SessionRevocationTests(APITestCase):

    def setUp(self):
        cache.clear()
        caches['account_limits'].clear()
        self.user = User.objects.create_user(email='ana@test.com', password=PASSWORD)

    def _login(self):
        response = self.client.post(
            LOGIN_URL, {'email': 'ana@test.com', 'password': PASSWORD}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.data['refresh']

    def _refresh(self, token):
        return self.client.post(REFRESH_URL, {'refresh': token}, format='json')

    def test_rotated_refresh_token_cannot_be_reused(self):
        old_token = self._login()

        first = self._refresh(old_token)
        reused = self._refresh(old_token)

        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertIn('refresh', first.data)
        self.assertEqual(reused.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self._refresh(first.data['refresh']).status_code, status.HTTP_200_OK)

    def test_logout_revokes_refresh_token(self):
        token = self._login()

        response = self.client.post(LOGOUT_URL, {'refresh': token}, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self._refresh(token).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_logout_with_invalid_token_is_rejected(self):
        response = self.client.post(LOGOUT_URL, {'refresh': 'no-es-un-token'}, format='json')

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_changing_password_revokes_open_sessions(self):
        token = self._login()
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            '/api/auth/change-password/',
            {
                'old_password': PASSWORD,
                'new_password': 'OtraClave789',
                'confirm_password': 'OtraClave789',
            },
            format='json',
        )
        self.client.force_authenticate(user=None)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self._refresh(token).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_resetting_password_revokes_open_sessions(self):
        token = self._login()

        self.user.set_password('OtraClave789')
        self.user.save()

        self.assertEqual(self._refresh(token).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_editing_profile_keeps_sessions(self):
        token = self._login()

        self.user.first_name = 'Ana María'
        self.user.save()

        self.assertEqual(self._refresh(token).status_code, status.HTTP_200_OK)
