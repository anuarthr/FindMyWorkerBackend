"""
Tests de roles al registrarse y de permisos de administración.

Cubre:
- El registro solo admite CLIENT y WORKER (ADMIN y COMPANY se rechazan)
- Validadores de contraseña de Django en el registro
- Email en minúsculas, único sin distinguir mayúsculas y login sin distinguirlas
- Los permisos de administración dependen de is_staff, no del rol
- /api/users/me/ expone is_staff en solo lectura
"""
from django.contrib.auth import get_user_model
from django.core.cache import cache, caches
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from users.models import PortfolioItem, WorkerProfile

User = get_user_model()

REGISTER_URL = '/api/auth/register/'
LOGIN_URL = '/api/auth/login/'
STRONG_PASSWORD = 'ClaveSegura123'


class RegistrationRoleTests(APITestCase):
    """El rol elegido al registrarse no puede dar privilegios"""

    def setUp(self):
        # El límite de registros vive en la caché: se limpia entre tests.
        caches['account_limits'].clear()
        self.client = APIClient()

    def _register(self, **overrides):
        data = {
            'email': 'nuevo@test.com',
            'password': STRONG_PASSWORD,
            'first_name': 'Ana',
            'last_name': 'Ruiz',
            'role': 'CLIENT',
        }
        data.update(overrides)
        return self.client.post(REGISTER_URL, data, format='json')

    def test_register_as_admin_is_rejected(self):
        """Nadie puede registrarse como ADMIN"""
        response = self._register(role='ADMIN')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('role', response.data)
        self.assertFalse(User.objects.filter(email='nuevo@test.com').exists())

    def test_register_as_company_is_rejected_for_now(self):
        """COMPANY no tiene perfil ni panel: no se ofrece todavía"""
        response = self._register(role='COMPANY')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('role', response.data)

    def test_register_client(self):
        """Un cliente se registra sin privilegios ni perfil de trabajador"""
        response = self._register(role='CLIENT')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        user = User.objects.get(email='nuevo@test.com')
        self.assertEqual(user.role, 'CLIENT')
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertFalse(WorkerProfile.objects.filter(user=user).exists())

    def test_register_worker_creates_profile(self):
        """Un trabajador recibe su WorkerProfile al registrarse"""
        response = self._register(role='WORKER')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        user = User.objects.get(email='nuevo@test.com')
        self.assertEqual(response.data['worker_profile'], user.worker_profile.id)

    def test_register_without_role_defaults_to_client(self):
        """Sin rol, la cuenta es de cliente (antes daba error 500)"""
        response = self.client.post(
            REGISTER_URL,
            {'email': 'nuevo@test.com', 'password': STRONG_PASSWORD},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(User.objects.get(email='nuevo@test.com').role, 'CLIENT')

    def test_register_rejects_weak_passwords(self):
        """Se aplican los validadores de Django: largo mínimo, comunes y solo números"""
        for weak in ['corta1', 'password', '12345678']:
            with self.subTest(password=weak):
                response = self._register(password=weak)

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn('password', response.data)
        self.assertFalse(User.objects.filter(email='nuevo@test.com').exists())

    def test_register_stores_email_lowercase(self):
        """El email se guarda entero en minúsculas"""
        response = self._register(email='Ana.Ruiz@Test.COM')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(User.objects.filter(email='ana.ruiz@test.com').exists())

    def test_register_duplicate_email_with_other_case_is_rejected(self):
        """No se puede crear otra cuenta con el mismo email en otras mayúsculas"""
        User.objects.create_user(email='ana@test.com', password=STRONG_PASSWORD)

        response = self._register(email='ANA@test.com')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('email', response.data)
        self.assertEqual(User.objects.filter(email__iexact='ana@test.com').count(), 1)


class CaseInsensitiveLoginTests(APITestCase):
    """El login no distingue mayúsculas en el email"""

    def setUp(self):
        cache.clear()
        caches['account_limits'].clear()

    def _login(self, email, password=STRONG_PASSWORD):
        return self.client.post(LOGIN_URL, {'email': email, 'password': password}, format='json')

    def test_login_ignores_email_case(self):
        User.objects.create_user(email='ana@test.com', password=STRONG_PASSWORD)

        response = self._login('ANA@Test.com')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('access', response.data)

    def test_legacy_mixed_case_account_still_logs_in(self):
        """Las cuentas antiguas guardadas con mayúsculas siguen entrando"""
        user = User.objects.create_user(email='temp@test.com', password=STRONG_PASSWORD)
        User.objects.filter(pk=user.pk).update(email='Legacy.User@test.com')

        for typed in ['Legacy.User@test.com', 'legacy.user@test.com']:
            with self.subTest(typed=typed):
                self.assertEqual(self._login(typed).status_code, status.HTTP_200_OK)

    def test_ambiguous_case_duplicates_require_exact_email(self):
        """Si dos cuentas antiguas solo difieren en mayúsculas, hace falta el email exacto"""
        first = User.objects.create_user(email='temp1@test.com', password=STRONG_PASSWORD)
        second = User.objects.create_user(email='temp2@test.com', password='OtraClave456')
        User.objects.filter(pk=first.pk).update(email='Dup@test.com')
        User.objects.filter(pk=second.pk).update(email='dup@test.com')

        self.assertEqual(self._login('Dup@test.com').status_code, status.HTTP_200_OK)
        self.assertEqual(self._login('DUP@test.com').status_code, status.HTTP_401_UNAUTHORIZED)


class AdminPermissionTests(APITestCase):
    """Los permisos de administración vienen de is_staff, no del rol"""

    def setUp(self):
        cache.clear()
        self.worker = User.objects.create_user(
            email='worker@test.com', password=STRONG_PASSWORD, role='WORKER'
        )
        self.item = PortfolioItem.objects.create(
            worker=self.worker.worker_profile,
            title='Baño remodelado',
            description='Cambio de enchape y grifería',
        )
        self.url = f'/api/users/workers/portfolio/{self.item.pk}/'

    def test_role_admin_without_staff_cannot_touch_others_portfolio(self):
        """Una cuenta con rol ADMIN pero sin staff no modera portafolios ajenos"""
        fake_admin = User.objects.create_user(
            email='falso-admin@test.com', password=STRONG_PASSWORD, role='ADMIN'
        )
        self.client.force_authenticate(user=fake_admin)

        patch_response = self.client.patch(self.url, {'title': 'Cambiado'}, format='json')
        delete_response = self.client.delete(self.url)

        self.assertEqual(patch_response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(delete_response.status_code, status.HTTP_403_FORBIDDEN)
        self.item.refresh_from_db()
        self.assertEqual(self.item.title, 'Baño remodelado')

    def test_staff_can_moderate_portfolio(self):
        """Una cuenta staff sí puede retirar contenido de otro"""
        staff = User.objects.create_user(
            email='staff@test.com', password=STRONG_PASSWORD, role='CLIENT', is_staff=True
        )
        self.client.force_authenticate(user=staff)

        response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(PortfolioItem.objects.filter(pk=self.item.pk).exists())

    def test_owner_worker_can_edit(self):
        self.client.force_authenticate(user=self.worker)

        response = self.client.patch(self.url, {'title': 'Baño nuevo'}, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.item.refresh_from_db()
        self.assertEqual(self.item.title, 'Baño nuevo')


class CurrentUserEndpointTests(APITestCase):
    """/api/users/me/ informa is_staff sin dejar cambiarlo"""

    def test_me_includes_is_staff_read_only(self):
        user = User.objects.create_user(
            email='cliente@test.com', password=STRONG_PASSWORD, role='CLIENT'
        )
        self.client.force_authenticate(user=user)

        response = self.client.get('/api/users/me/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIs(response.data['is_staff'], False)

        patch_response = self.client.patch('/api/users/me/', {'is_staff': True}, format='json')
        self.assertEqual(patch_response.status_code, status.HTTP_200_OK)
        user.refresh_from_db()
        self.assertFalse(user.is_staff)

    def test_worker_catalog_does_not_expose_is_staff(self):
        """El catálogo público de trabajadores no muestra is_staff"""
        worker = User.objects.create_user(
            email='w@test.com', password=STRONG_PASSWORD, role='WORKER'
        )
        viewer = User.objects.create_user(
            email='v@test.com', password=STRONG_PASSWORD, role='CLIENT'
        )
        self.client.force_authenticate(user=viewer)

        response = self.client.get(f'/api/workers/{worker.worker_profile.id}/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotIn('is_staff', response.data['user'])
