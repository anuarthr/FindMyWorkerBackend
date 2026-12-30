"""
Tests de las cuentas de la demo pública.

Cubre:
- Una cuenta demo no puede cambiar su contraseña (la comparten todos los visitantes), tampoco
  con un enlace por correo
- Una cuenta demo no entra al admin de Django, aunque sea staff
- seed_demo deja la demo completa en una base nueva (trabajadores verificados,
  con oficio, bio, tarifa y ubicación) y se puede repetir sin duplicar nada
- El portafolio demo guarda las fotos de users/demo_photos
- seed_demo crea un admin demo staff que no es superusuario y marca todo como demo
- seed_demo --reset-passwords restaura la contraseña compartida
- La demo vive en Santa Marta (Colombia) y restaura lo que editen los visitantes
- Hay al menos dos trabajadores por oficio, para que el buscador y el asistente comparen, y
  nadie puede entrar con las cuentas que no salen en el inicio de sesión
- El administrador tiene dos trabajadores por verificar, y otra vez después de cada arranque
- Un arranque sin nada que restaurar solo hace una consulta, y un trabajador queda entero o no queda
- seed_demo --reset lo recrea todo: las órdenes, sus horas, sus reseñas y sus mensajes
- La API dice qué cuentas son de ejemplo
- seed_demo --reset-on (SEED_DEMO_RESET en el arranque) reinicia la demo una sola vez, el
  día indicado
"""
import shutil
import tempfile
from datetime import datetime
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.contrib.gis.geos import Point
from django.core import mail
from django.core.cache import caches
from django.core.management import call_command
from django.db.models import Count
from django.test import TestCase, override_settings
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from PIL import Image, ImageChops, ImageStat
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from orders.models import Message, Review, ServiceOrder, WorkHoursLog
from users.demo_people import MORE_CLIENTS, MORE_WORKERS, PENDING_WORKERS
from users.management.commands import seed_demo
from users.management.commands.seed_demo import (
    DEMO_ADMIN_EMAIL,
    DEMO_CLIENT_EMAIL,
    DEMO_PASSWORD,
    DEMO_PHOTOS_DIR,
    WORKERS,
    demo_emails,
)
from users.models import PortfolioItem, WorkerProfile

User = get_user_model()

CHANGE_PASSWORD_URL = '/api/auth/change-password/'
RESET_URL = '/api/auth/password-reset/'
RESET_CONFIRM_URL = '/api/auth/password-reset-confirm/'


class DemoPasswordGuardTests(APITestCase):
    """La contraseña compartida de la demo no se puede cambiar"""

    def setUp(self):
        # Los límites de peticiones viven en la caché: ningún test hereda los de otro.
        for each in caches.all():
            each.clear()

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

    def test_demo_account_gets_no_reset_link(self):
        """La respuesta es la misma que para un correo sin cuenta"""
        User.objects.create_user(email='demo@test.com', password=DEMO_PASSWORD, is_demo=True)

        demo, nobody = (
            self.client.post(RESET_URL, {'email': email}, format='json')
            for email in ('demo@test.com', 'nadie@test.com')
        )

        self.assertEqual(demo.status_code, status.HTTP_200_OK)
        self.assertEqual((demo.status_code, demo.data), (nobody.status_code, nobody.data))
        self.assertEqual(mail.outbox, [])

    def test_reset_link_does_not_work_with_a_demo_account(self):
        """Con uno auténtico responde lo mismo que con uno inventado"""
        demo = User.objects.create_user(email='demo@test.com', password=DEMO_PASSWORD, is_demo=True)

        genuine, made_up = (
            self.client.post(
                RESET_CONFIRM_URL,
                {
                    'uid': urlsafe_base64_encode(force_bytes(demo.pk)),
                    'token': token,
                    'new_password': 'OtraClave789',
                    'confirm_password': 'OtraClave789',
                },
                format='json',
            )
            for token in (default_token_generator.make_token(demo), 'no-es-un-token')
        )

        self.assertEqual(genuine.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual((genuine.status_code, genuine.data), (made_up.status_code, made_up.data))
        demo.refresh_from_db()
        self.assertTrue(demo.check_password(DEMO_PASSWORD))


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

    def _counts(self):
        """Cuántas filas hay de cada cosa que crea la siembra, y cuántas órdenes en cada estado"""
        models = (User, ServiceOrder, WorkHoursLog, Review, Message, PortfolioItem)
        by_status = ServiceOrder.objects.values_list('status').annotate(Count('id'))
        return [model.objects.count() for model in models], dict(by_status)

    def test_seed_creates_complete_verified_workers(self):
        """En una base nueva, los trabajadores demo quedan contratables y visibles"""
        self._seed()

        for data in WORKERS + MORE_WORKERS:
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

        self.assertEqual(
            set(User.objects.filter(is_demo=True).values_list('email', flat=True)), set(demo_emails())
        )
        self.assertEqual(User.objects.count(), 2 + len(WORKERS + MORE_WORKERS + PENDING_WORKERS + MORE_CLIENTS))

    def test_seed_is_idempotent(self):
        """Correrlo en cada arranque no duplica cuentas, órdenes, horas, mensajes ni fotos"""
        self._seed()
        counts = self._counts()

        self._seed()

        self.assertEqual(self._counts(), counts)

    def test_reset_creates_everything_again(self):
        """Lo que hicieron los visitantes se va, y vuelven las órdenes con sus horas, reseñas y mensajes"""
        self._seed()
        counts = self._counts()
        ServiceOrder.objects.filter(status='ACCEPTED').update(status='CANCELLED')
        WorkHoursLog.objects.all().delete()
        Message.objects.all().delete()

        self._seed('--reset')

        self.assertEqual(self._counts(), counts)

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

        for data in WORKERS + MORE_WORKERS + PENDING_WORKERS:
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

    def test_every_trade_has_somebody_to_compare_with(self):
        """Al menos dos trabajadores por oficio, y no todas las reseñas son buenas"""
        self._seed()
        trades = dict(WorkerProfile.objects.values_list('profession').annotate(Count('id')))

        self.assertEqual(set(trades), set(WorkerProfile.ProfessionChoices.values))
        self.assertGreaterEqual(min(trades.values()), 2, trades)
        self.assertTrue(Review.objects.filter(rating__lte=3).exists())

    def test_nobody_logs_in_as_the_people_out_of_the_login_page(self):
        """Solo las cuentas del inicio de sesión tienen la contraseña compartida"""
        self._seed()
        self._seed('--reset-passwords')

        for person in MORE_WORKERS + PENDING_WORKERS + MORE_CLIENTS:
            with self.subTest(person=person['email']):
                self.assertFalse(User.objects.get(email=person['email']).has_usable_password())
        for worker in WORKERS:
            self.assertTrue(User.objects.get(email=worker['email']).check_password(DEMO_PASSWORD))

    def test_two_workers_wait_for_the_administrator(self):
        """Sin ellos entraría a una pantalla vacía. Si un visitante los verifica, el siguiente arranque los devuelve"""
        self._seed()
        emails = {worker['email'] for worker in PENDING_WORKERS}
        self.assertEqual(len({worker['profession'] for worker in PENDING_WORKERS}), 2)
        self.assertFalse(ServiceOrder.objects.filter(worker__user__email__in=emails).exists())
        administrator = APIClient()
        administrator.force_authenticate(user=User.objects.get(email=DEMO_ADMIN_EMAIL))

        def waiting():
            workers = administrator.get('/api/admin/workers/pending/').data
            return {worker['user']['email']: worker['id'] for worker in workers}

        self.assertEqual(set(waiting()), emails)
        for pk in waiting().values():
            self.assertEqual(administrator.post(f'/api/admin/workers/{pk}/approve/').status_code, status.HTTP_200_OK)
        self.assertEqual(waiting(), {})

        self._seed()

        self.assertEqual(set(waiting()), emails)

    def test_the_other_clients_write_the_other_reviews(self):
        """Las órdenes nuevas no llenan la lista de la cuenta de cliente que comparten los visitantes"""
        self._seed()

        own = ServiceOrder.objects.filter(client__email=DEMO_CLIENT_EMAIL)
        self.assertEqual(own.count(), sum('client' not in order for worker in WORKERS for order in worker['orders']))
        others = Review.objects.exclude(service_order__client__email=DEMO_CLIENT_EMAIL)
        self.assertEqual(others.count(), sum(len(worker['orders']) for worker in MORE_WORKERS))

        # Cada reseña lleva su fecha, no la del día de la siembra.
        first = MORE_WORKERS[0]
        ages = [
            (timezone.localdate() - timezone.localdate(review.created_at)).days
            for review in others.filter(service_order__worker__user__email=first['email']).order_by('-created_at')
        ]
        self.assertEqual(ages, [order['reviewed'] for order in first['orders']])

    def test_a_boot_with_nothing_to_restore_only_reads(self):
        """El plan gratuito la corre en cada despertar, antes de abrir el puerto: una consulta"""
        self._seed()

        with self.assertNumQueries(1):
            self._seed()

    def test_a_worker_cut_halfway_is_whole_after_the_next_boot(self):
        """Si el arranque se corta al crear un trabajador, no queda uno sin reseñas"""
        with patch.object(seed_demo.Command, '_create_orders', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self._seed()
        self.assertFalse(WorkerProfile.objects.exists())

        self._seed()

        self.assertEqual(WorkerProfile.objects.count(), len(WORKERS + MORE_WORKERS + PENDING_WORKERS))
        self.assertFalse(WorkerProfile.objects.filter(is_verified=True, average_rating=0).exists())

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


class SampleAccountFlagTests(APITestCase):
    """La API dice qué cuentas son de ejemplo, y nadie puede cambiarlo"""

    def setUp(self):
        self.sample = User.objects.create_user(
            email='ejemplo@test.com', password='ClaveSegura123', role='WORKER', is_demo=True
        )
        self.person = User.objects.create_user(email='real@test.com', password='ClaveSegura123', role='WORKER')

    def test_a_worker_says_whether_they_are_a_sample(self):
        self.client.force_authenticate(user=self.person)

        for user, expected in ((self.sample, True), (self.person, False)):
            with self.subTest(expected=expected):
                response = self.client.get(f'/api/workers/{user.worker_profile.pk}/')
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertIs(response.data['user']['is_demo'], expected)

    def test_nobody_changes_it(self):
        for user, expected in ((self.sample, True), (self.person, False)):
            with self.subTest(expected=expected):
                self.client.force_authenticate(user=user)
                response = self.client.patch('/api/users/me/', {'is_demo': not expected}, format='json')
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                user.refresh_from_db()
                self.assertIs(user.is_demo, expected)
