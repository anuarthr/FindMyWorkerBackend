"""
Tests de lo que las cuentas dejan en el registro del servidor: cada una sale con su número,
nunca con su correo.

Cubre:
- Registrarse, también cuando falla: con un correo repetido y con dos registros a la vez
- Cambiar el perfil, el portafolio, el panel de administración y validate_corpus
- Un correo que el proveedor no entrega
"""
import logging
import unittest
from contextlib import contextmanager
from io import BytesIO, StringIO
from smtplib import SMTPRecipientsRefused
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import override_settings
from PIL import Image
from rest_framework.test import APITestCase

from users.models import WorkerProfile

User = get_user_model()

REGISTER_URL = '/api/auth/register/'
PORTFOLIO_URL = '/api/users/workers/portfolio/'
DASHBOARD_URL = '/api/users/admin/dashboard/'
ANA = 'ana@example.com'


@contextmanager
def server_log():
    """Lo que el servidor escribe de verdad: la consola de LOGGING, con su formato."""
    with patch.object(logging.getHandlerByName('console'), 'stream', StringIO()) as written:
        yield written


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AccountLogTests(APITestCase):

    def setUp(self):
        for cache in caches.all():  # los límites de peticiones y el panel
            cache.clear()
            self.addCleanup(cache.clear)
        # La primera cuenta no tiene perfil: así el número de una cuenta no es el de su perfil.
        self.ana = User.objects.create_user(email=ANA, password='ClaveSegura123')

    def sign_up(self, email, role='CLIENT'):
        data = {'email': email, 'password': 'ClaveSegura123', 'first_name': 'Luz', 'last_name': 'Paz', 'role': role}
        return self.client.post(REGISTER_URL, data, format='json')

    def assertLines(self, log, *lines):
        """El registro tiene estas líneas, y ningún correo"""
        for line in lines:
            self.assertRegex(log.getvalue(), rf'(?m)(^| ){line}$')
        self.assertNotIn('@', log.getvalue())

    def test_signing_up(self):
        for role, lines in (
            ('CLIENT', ()),
            ('WORKER', (
                'WorkerProfile creado automáticamente para usuario {}',
                'Dashboard cache invalidated: new worker profile for user {}',
            )),
        ):
            with self.subTest(role), server_log() as log:
                response = self.sign_up(f'{role}@example.com', role)

                self.assertEqual(response.status_code, 201, response.data)
                number = User.objects.get(role=role, first_name='Luz').pk
                lines += ('Dashboard cache invalidated: new user {} created',)
                self.assertLines(log, *(line.format(number) for line in lines))

    def test_signing_up_with_a_taken_email(self):
        with server_log() as log:
            response = self.sign_up(ANA)

        self.assertEqual(response.status_code, 400)
        self.assertLines(log, f'Bad Request: {REGISTER_URL}')

    @unittest.skipUnless(connection.vendor == 'postgresql', 'el texto del fallo lo escribe PostgreSQL')
    def test_signing_up_twice_at_once(self):
        """La base rechaza la segunda: queda el fallo entero, menos el correo que se repite"""
        create_user = User.objects.create_user

        def after_the_other(**fields):
            create_user(**fields)  # la otra petición, que llegó cuando esta ya había mirado
            return create_user(**fields)

        self.client.raise_request_exception = False
        with patch.object(User.objects, 'create_user', after_the_other), server_log() as log:
            response = self.sign_up('luz@example.com')

        self.assertEqual(response.status_code, 500)
        self.assertLines(
            log, f'Internal Server Error: {REGISTER_URL}', r'DETAIL:  Key \(email\)=\(\[correo\]\) already exists\.'
        )

    def test_a_reset_email_that_is_not_delivered(self):
        refused = SMTPRecipientsRefused({ANA: (550, b'<ana@example.com>: no such user')})
        with patch('django.core.mail.backends.locmem.EmailBackend.send_messages', side_effect=refused), \
                server_log() as log:
            response = self.client.post('/api/auth/password-reset/', {'email': ANA}, format='json')

        self.assertEqual(response.status_code, 200)
        self.assertLines(log, rf'Password reset email could not be sent \(user id {self.ana.pk}\)')
        self.assertIn("SMTPRecipientsRefused: {'[correo]': (550, b'<[correo]>: no such user')}", log.getvalue())

    @override_settings(STORAGES={'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'}})
    def test_the_profile_and_the_portfolio(self):
        worker = User.objects.create_user(email='worker@example.com', password=None, role='WORKER')
        self.client.force_authenticate(worker)
        photo = BytesIO()
        Image.new('RGB', (40, 30)).save(photo, 'PNG')
        photo = SimpleUploadedFile('cocina.png', photo.getvalue(), 'image/png')
        with server_log() as log:
            responses = [
                self.client.patch('/api/workers/me/', {'bio': 'Cambio sifones'}, format='json'),
                # Un título lo escribe una persona, y puede escribir lo que quiera.
                self.client.post(PORTFOLIO_URL, {'title': f'Cocina de {ANA}', 'image': photo}, format='multipart'),
            ]
            item = responses[-1].data['id']
            responses.append(self.client.patch(f'{PORTFOLIO_URL}{item}/', {'title': 'Baño'}, format='json'))
            responses.append(self.client.delete(f'{PORTFOLIO_URL}{item}/'))

        self.assertEqual([response.status_code for response in responses], [200, 201, 200, 204])
        self.assertLines(
            log,
            f'Cache de recomendación invalidado por actualización del usuario {worker.pk}',
            rf'Portfolio item creado: Cocina de \[correo\] \(ID: {item}\) por el usuario {worker.pk}',
            rf'Portfolio item actualizado: Baño \(ID: {item}\) por el usuario {worker.pk}',
            rf'Portfolio item eliminado: Baño \(ID: {item}\) por el usuario {worker.pk}',
        )

    def test_the_admin_dashboard(self):
        self.client.force_authenticate(User.objects.create_superuser(email='admin@example.com', password=None))
        admin = User.objects.get(is_superuser=True).pk
        with server_log() as log:
            answers = [self.client.get(DASHBOARD_URL).status_code]
            with patch('users.views.admin_views.DashboardService.get_full_metrics', side_effect=OSError('sin base')):
                answers.append(self.client.get(DASHBOARD_URL).status_code)

        self.assertEqual(answers, [200, 500])
        self.assertLines(
            log,
            f'Dashboard metrics retrieved successfully by admin user {admin}',
            f'Error generating dashboard metrics for user {admin}: sin base',
        )

    def test_the_corpus_report(self):
        """No es el registro, pero sin consola en Render lo que escribe un comando acaba en él"""
        without_bio, short_bio = (
            User.objects.create_user(email=f'{name}@example.com', password=None, role='WORKER').pk
            for name in ('primero', 'segundo')
        )
        WorkerProfile.objects.filter(user=short_bio).update(bio='Pinto', profession='PAINTER')
        written = StringIO()

        call_command('validate_corpus', detailed=True, stdout=written)

        lines = written.getvalue().splitlines()
        self.assertTrue(any(line.startswith(f'  - usuario {without_bio} (') for line in lines), lines)
        self.assertIn(f'  - usuario {short_bio}: "Pinto..." (5 chars)', lines)
        self.assertIn(f'  - usuario {short_bio}', lines)
        self.assertNotIn('@', written.getvalue())
