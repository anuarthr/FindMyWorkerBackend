"""
Tests de las cuentas de la demo pública.

Cubre:
- Una cuenta demo no puede cambiar su contraseña (la comparten todos los visitantes)
- Una cuenta demo no entra al admin de Django, aunque sea staff
- seed_demo deja la demo completa en una base nueva (trabajadores verificados,
  con oficio, bio, tarifa y ubicación) y se puede repetir sin duplicar nada
- El portafolio demo guarda las fotos de users/demo_photos
- seed_demo crea un admin demo staff que no es superusuario y marca todo como demo
- seed_demo --reset-passwords restaura la contraseña compartida
- La demo vive en Santa Marta (Colombia) y restaura lo que editen los visitantes
- seed_demo --reset-on (SEED_DEMO_RESET en el arranque) reinicia la demo una sola vez, el
  día indicado
"""
import shutil
import tempfile
from datetime import datetime
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image, ImageChops, ImageStat
from rest_framework import status
from rest_framework.test import APITestCase

from orders.models import Review, ServiceOrder
from users.management.commands.seed_demo import (
    DEMO_ADMIN_EMAIL,
    DEMO_CLIENT_EMAIL,
    DEMO_PASSWORD,
    DEMO_PHOTOS_DIR,
    WORKERS,
)
from users.models import PortfolioItem, WorkerProfile

User = get_user_model()

CHANGE_PASSWORD_URL = '/api/auth/change-password/'


class DemoPasswordGuardTests(APITestCase):
    """La contraseña compartida de la demo no se puede cambiar"""

    def _change_password(self, user, old_password):
        self.client.force_authenticate(user=user)
        return self.client.post(
            CHANGE_PASSWORD_URL,
            {
                'old_password': old_password,
                'new_password': 'OtraClave789',
                'confirm_password': 'OtraClave789',
            },
            format='json',
        )

    def test_demo_account_cannot_change_password(self):
        demo = User.objects.create_user(email='demo@test.com', password=DEMO_PASSWORD, is_demo=True)

        response = self._change_password(demo, DEMO_PASSWORD)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn('demostración', response.data['detail'])
        demo.refresh_from_db()
        self.assertTrue(demo.check_password(DEMO_PASSWORD))

    def test_regular_account_can_still_change_password(self):
        user = User.objects.create_user(email='real@test.com', password='ClaveSegura123')

        response = self._change_password(user, 'ClaveSegura123')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        user.refresh_from_db()
        self.assertTrue(user.check_password('OtraClave789'))


class DemoAdminSiteTests(TestCase):
    """El admin de Django queda cerrado para cualquier cuenta demo"""

    def test_demo_staff_cannot_open_django_admin(self):
        demo_admin = User.objects.create_user(
            email='demo_admin@test.com', password=DEMO_PASSWORD,
            role='ADMIN', is_staff=True, is_demo=True,
        )
        self.client.force_login(demo_admin)

        response = self.client.get('/admin/')

        self.assertEqual(response.status_code, 302)
        self.assertIn('/admin/login/', response['Location'])

    def test_real_staff_can_open_django_admin(self):
        staff = User.objects.create_user(
            email='staff@test.com', password='ClaveSegura123',
            is_staff=True, is_superuser=True,
        )
        self.client.force_login(staff)

        response = self.client.get('/admin/')

        self.assertEqual(response.status_code, 200)


class SeedDemoTests(TestCase):
    """seed_demo deja una demo usable y segura"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Las imágenes del portafolio demo van a una carpeta temporal.
        cls._media_root = tempfile.mkdtemp(prefix='fmw-seed-demo-')
        cls._media_override = override_settings(MEDIA_ROOT=cls._media_root)
        cls._media_override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._media_override.disable()
        shutil.rmtree(cls._media_root, ignore_errors=True)
        super().tearDownClass()

    def _seed(self, *args):
        call_command('seed_demo', *args, stdout=StringIO())

    def test_seed_creates_complete_verified_workers(self):
        """En una base nueva, los trabajadores demo quedan contratables y visibles"""
        self._seed()

        for data in WORKERS:
            with self.subTest(worker=data['email']):
                profile = WorkerProfile.objects.get(user__email=data['email'])
                self.assertEqual(profile.profession, data['profession'])
                self.assertEqual(profile.bio, data['bio'])
                self.assertEqual(profile.hourly_rate, data['hourly_rate'])
                self.assertEqual(profile.years_experience, data['years_experience'])
                self.assertIsNotNone(profile.location)
                self.assertTrue(profile.is_verified)
                self.assertGreater(profile.average_rating, 0)

    def test_seed_portfolio_uses_the_bundled_photos(self):
        """Cada trabajo del portafolio demo guarda su foto de users/demo_photos"""
        self._seed()

        for data in WORKERS:
            for entry in data['portfolio']:
                with self.subTest(item=entry['title']):
                    item = PortfolioItem.objects.get(
                        worker__user__email=data['email'], title=entry['title']
                    )
                    # PortfolioItem.save() recompresses the image, so compare pixels.
                    with item.image.open('rb') as stored, \
                            Image.open(stored) as got, \
                            Image.open(DEMO_PHOTOS_DIR / entry['photo']) as bundled:
                        self.assertEqual(got.size, bundled.size)
                        diff = ImageChops.difference(got.convert('RGB'), bundled.convert('RGB'))
                        self.assertLess(max(ImageStat.Stat(diff).mean), 4)

    def test_seed_marks_demo_accounts_and_creates_demo_admin(self):
        self._seed()

        demo_admin = User.objects.get(email=DEMO_ADMIN_EMAIL)
        self.assertTrue(demo_admin.is_staff)
        self.assertFalse(demo_admin.is_superuser)
        self.assertTrue(demo_admin.is_demo)
        self.assertTrue(demo_admin.check_password(DEMO_PASSWORD))

        emails = [DEMO_CLIENT_EMAIL, DEMO_ADMIN_EMAIL] + [w['email'] for w in WORKERS]
        self.assertEqual(User.objects.filter(email__in=emails, is_demo=True).count(), len(emails))

    def test_seed_is_idempotent(self):
        """Correrlo en cada arranque no duplica cuentas, órdenes ni fotos"""
        self._seed()
        counts = (
            User.objects.count(),
            ServiceOrder.objects.count(),
            Review.objects.count(),
            PortfolioItem.objects.count(),
        )

        self._seed()

        self.assertEqual(counts, (
            User.objects.count(),
            ServiceOrder.objects.count(),
            Review.objects.count(),
            PortfolioItem.objects.count(),
        ))

    def test_seed_flags_accounts_created_before_is_demo(self):
        """Las cuentas demo que ya existían quedan marcadas sin tocar su contraseña"""
        existing = User.objects.create_user(
            email=DEMO_CLIENT_EMAIL, password='CambiadaPorAlguien1', role='CLIENT'
        )
        self.assertFalse(existing.is_demo)

        self._seed()

        existing.refresh_from_db()
        self.assertTrue(existing.is_demo)
        self.assertTrue(existing.check_password('CambiadaPorAlguien1'))

    def test_reset_passwords_restores_shared_password(self):
        self._seed()
        worker = User.objects.get(email=WORKERS[0]['email'])
        worker.set_password('CambiadaPorAlguien1')
        worker.save()

        self._seed('--reset-passwords')

        worker.refresh_from_db()
        self.assertTrue(worker.check_password(DEMO_PASSWORD))

    def test_seed_places_demo_in_santa_marta(self):
        """Los trabajadores demo quedan cerca del centro del mapa (Santa Marta)"""
        self._seed()
        center = Point(-74.1990, 11.2404, srid=4326)

        for data in WORKERS:
            with self.subTest(worker=data['email']):
                profile = WorkerProfile.objects.select_related('user').get(user__email=data['email'])
                distance_km = profile.location.distance(center) * 111
                self.assertLess(distance_km, 10)
                self.assertEqual(profile.user.city, 'Santa Marta')
                self.assertEqual(profile.user.country, 'Colombia')
                self.assertTrue(profile.user.phone_number.startswith('+57'))

        client = User.objects.get(email=DEMO_CLIENT_EMAIL)
        self.assertEqual(client.country, 'Colombia')

    def test_seed_restores_demo_data_edited_by_visitors(self):
        """Nombre, contacto y perfil de las cuentas demo vuelven a su estado en cada corrida"""
        self._seed()
        User.objects.filter(email=DEMO_CLIENT_EMAIL).update(first_name='Cambiado', city='Otra')
        WorkerProfile.objects.filter(user__email=WORKERS[0]['email']).update(
            bio='Texto cambiado', hourly_rate=1, is_verified=False
        )

        self._seed()

        client = User.objects.get(email=DEMO_CLIENT_EMAIL)
        self.assertEqual(client.first_name, 'Ana')
        self.assertEqual(client.city, 'Santa Marta')
        profile = WorkerProfile.objects.get(user__email=WORKERS[0]['email'])
        self.assertEqual(profile.bio, WORKERS[0]['bio'])
        self.assertEqual(profile.hourly_rate, WORKERS[0]['hourly_rate'])
        self.assertTrue(profile.is_verified)

    def test_seed_creates_content_only_for_new_workers(self):
        """Con los trabajadores ya creados, no vuelve a crear órdenes ni fotos"""
        self._seed()
        worker_email = WORKERS[0]['email']
        ServiceOrder.objects.filter(worker__user__email=worker_email).delete()

        self._seed()

        self.assertFalse(ServiceOrder.objects.filter(worker__user__email=worker_email).exists())

    def _demo_worker_pk(self):
        return User.objects.get(email=WORKERS[0]['email']).pk

    def _seed_at(self, year, month, day, hour, *args, stderr=None):
        """Siembra con el reloj en ese momento (hora de Colombia), como un arranque."""
        moment = timezone.make_aware(datetime(year, month, day, hour))
        with patch('django.utils.timezone.now', return_value=moment):
            call_command('seed_demo', *args, stdout=StringIO(), stderr=stderr or StringIO())

    def test_reset_on_today_resets_the_demo(self):
        """Con la fecha de hoy, borra la demo y la vuelve a crear completa"""
        self._seed_at(2026, 12, 4, 10)
        before = self._demo_worker_pk()
        ServiceOrder.objects.filter(worker__user__email=WORKERS[0]['email']).delete()

        self._seed_at(2026, 12, 5, 9, '--reset-on', '2026-12-05')

        self.assertNotEqual(self._demo_worker_pk(), before)
        self.assertTrue(ServiceOrder.objects.filter(worker__user__email=WORKERS[0]['email']).exists())

    def test_reset_on_today_resets_only_once(self):
        """Los arranques siguientes de ese día no vuelven a borrar la demo"""
        self._seed_at(2026, 12, 4, 10)
        self._seed_at(2026, 12, 5, 9, '--reset-on', '2026-12-05')
        after_reset = self._demo_worker_pk()

        self._seed_at(2026, 12, 5, 11, '--reset-on', '2026-12-05')
        self._seed_at(2026, 12, 5, 20, '--reset-on', '2026-12-05')

        self.assertEqual(self._demo_worker_pk(), after_reset)

    def test_reset_on_a_time_resets_once_after_it(self):
        """Con hora, reinicia en el primer arranque desde esa hora, aunque ya hubo uno ese día"""
        self._seed_at(2026, 12, 5, 8)
        before = self._demo_worker_pk()

        self._seed_at(2026, 12, 5, 9, '--reset-on', '2026-12-05T10:00')
        self.assertEqual(self._demo_worker_pk(), before)

        self._seed_at(2026, 12, 5, 11, '--reset-on', '2026-12-05T10:00')
        after_reset = self._demo_worker_pk()
        self.assertNotEqual(after_reset, before)

        self._seed_at(2026, 12, 5, 12, '--reset-on', '2026-12-05T10:00')
        self.assertEqual(self._demo_worker_pk(), after_reset)

    def test_reset_on_another_day_keeps_the_demo(self):
        """Pasado ese día se ignora: olvidar la variable no borra la demo en cada arranque"""
        self._seed_at(2026, 12, 4, 10)
        before = self._demo_worker_pk()

        self._seed_at(2026, 12, 6, 9, '--reset-on', '2026-12-05')

        self.assertEqual(self._demo_worker_pk(), before)

    def test_reset_on_empty_or_invalid_value_keeps_the_demo(self):
        """Sin variable, o con un valor que no es fecha, no se borra nada"""
        self._seed_at(2026, 12, 4, 10)
        before = self._demo_worker_pk()
        stderr = StringIO()

        self._seed_at(2026, 12, 5, 9, '--reset-on', '')
        self._seed_at(2026, 12, 5, 9, '--reset-on', 'mañana', stderr=stderr)

        self.assertEqual(self._demo_worker_pk(), before)
        self.assertIn('YYYY-MM-DD', stderr.getvalue())

    def test_new_users_default_to_colombia(self):
        user = User.objects.create_user(email='nueva@test.com', password='ClaveSegura123')

        self.assertEqual(user.country, 'Colombia')
