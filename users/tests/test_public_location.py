"""
Las demás cuentas reciben la zona de un trabajador. El punto que marcó solo lo reciben él y
los administradores.
"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TransactionTestCase
from django.urls import reverse
from rest_framework.test import APITestCase

from mcp_server.zones import distance_km
from users.models import WorkerProfile
from users.public_location import public_point

# Dos esquinas de la misma celda, un punto de la celda de al lado y otro a unos 20 km.
MARKED = Point(-74.2048, 11.2402, srid=4326)
SAME_CELL = Point(-74.2002, 11.2448, srid=4326)
NEXT_CELL = Point(-74.1998, 11.2448, srid=4326)
FAR = Point(-74.2048, 11.0602, srid=4326)


class PublicPointTests(SimpleTestCase):

    def test_it_is_near_the_point_and_it_is_not_the_point(self):
        for owner_id in range(1, 201):
            for point in (MARKED, SAME_CELL):
                shown = public_point(point, owner_id)
                away = distance_km(point.y, point.x, shown.y, shown.x)
                self.assertTrue(0.1 < away < 0.6, (owner_id, away))

    def test_moving_inside_the_cell_does_not_change_it(self):
        shown = public_point(MARKED, 7).coords
        self.assertEqual(public_point(SAME_CELL, 7).coords, shown)
        self.assertNotEqual(public_point(NEXT_CELL, 7).coords, shown)

    def test_the_workers_of_a_cell_are_not_on_top_of_each_other(self):
        self.assertEqual(len({public_point(MARKED, owner_id).coords for owner_id in range(1, 101)}), 100)

    def test_it_is_always_the_same(self):
        """Los perfiles guardados no se vuelven a calcular: si esto cambia, hace falta una migración."""
        shown = public_point(MARKED, 7)
        self.assertEqual((shown.coords, shown.srid), ((-74.20294, 11.241627), 4326))

    def test_without_a_point_there_is_no_area(self):
        self.assertIsNone(public_point(None, 7))


class PublicLocationTests(APITestCase):

    def setUp(self):
        cache.clear()  # el modelo y los límites de peticiones de otras pruebas
        self.addCleanup(cache.clear)
        self.profile = self.worker('ines@test.com', MARKED)
        self.shown = public_point(MARKED, self.profile.user_id)
        self.client.force_authenticate(self.account('cliente@test.com', role='CLIENT'))

    @staticmethod
    def account(email, **fields):
        return get_user_model().objects.create_user(email=email, password=None, **fields)

    def worker(self, email, location):
        profile, _ = WorkerProfile.objects.update_or_create(user=self.account(email, role='WORKER'), defaults={
            'profession': 'PLUMBER', 'bio': 'Destapo lavaplatos y cambio sifones.', 'is_verified': True,
            'average_rating': Decimal('4.6'), 'location': location,
        })
        return profile

    def search(self, **filters):
        return self.client.post(
            reverse('worker-recommend'), {'query': 'lavaplatos', 'strategy': 'hybrid', **filters}, format='json',
        )

    def test_other_accounts_get_the_area(self):
        found = {
            'la lista': (self.client.get('/api/workers/'), lambda data: data['results'][0]),
            'la ficha': (self.client.get(f'/api/workers/{self.profile.pk}/'), lambda data: data),
            'la búsqueda': (self.search(), lambda data: data['recommendations'][0]),
        }
        self.client.force_authenticate(None)
        found['la búsqueda sin cuenta'] = (self.search(), lambda data: data['recommendations'][0])
        for name, (response, row) in found.items():
            with self.subTest(name):
                worker = row(response.data)
                self.assertEqual((worker['longitude'], worker['latitude']), self.shown.coords)
                self.assertNotIn(str(MARKED.x), response.content.decode())
                self.assertNotIn(str(MARKED.y), response.content.decode())

    def test_the_owner_and_who_approves_the_profile_get_the_point(self):
        WorkerProfile.objects.filter(pk=self.profile.pk).update(is_verified=False)
        admin = self.account('admin@test.com', is_staff=True)
        for user, url, row in (
            (self.profile.user, '/api/workers/me/', lambda data: data),
            (admin, '/api/admin/workers/pending/', lambda data: data[0]),
            (admin, f'/api/admin/workers/{self.profile.pk}/', lambda data: data),
        ):
            with self.subTest(url):
                self.client.force_authenticate(user)
                worker = row(self.client.get(url).data)
                self.assertEqual((worker['longitude'], worker['latitude']), MARKED.coords)

    def test_the_distance_the_radius_and_the_order_start_from_the_area(self):
        """Con la zona puesta lejos del punto a propósito, se ve de cuál de los dos sale cada cosa."""
        rosa = self.worker('rosa@test.com', FAR)
        WorkerProfile.objects.filter(pk=self.profile.pk).update(public_location=FAR)
        WorkerProfile.objects.filter(pk=rosa.pk).update(public_location=MARKED)
        for radius, expected in ((5, [rosa.pk]), (50, [rosa.pk, self.profile.pk])):
            with self.subTest('la lista', radius=radius):
                rows = self.client.get('/api/workers/', {'lat': MARKED.y, 'lng': MARKED.x, 'radius': radius}).data
                self.assertEqual([row['id'] for row in rows['results']], expected)
            with self.subTest('la búsqueda', radius=radius):
                rows = self.search(latitude=MARKED.y, longitude=MARKED.x, max_distance_km=radius).data
                away = {row['id']: row['recommendation_details']['distance_km'] for row in rows['recommendations']}
                self.assertEqual(away, dict(zip(expected, (0, 19.98))))

    def test_the_area_follows_the_point(self):
        self.client.force_authenticate(self.profile.user)
        for point, area in ((SAME_CELL, self.shown), (NEXT_CELL, public_point(NEXT_CELL, self.profile.user_id))):
            with self.subTest(point.coords):
                sent = {'latitude': point.y, 'longitude': point.x}
                self.assertEqual(self.client.patch('/api/workers/me/', sent, format='json').status_code, 200)
                self.profile.refresh_from_db()
                self.assertEqual(self.profile.location.coords, point.coords)
                self.assertEqual(self.profile.public_location.coords, area.coords)

    def test_saving_only_some_fields(self):
        self.profile.location = NEXT_CELL
        self.profile.save(update_fields=['bio'])
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.public_location.coords, self.shown.coords)
        self.profile.location = NEXT_CELL
        self.profile.save(update_fields=['location'])
        self.profile.refresh_from_db()
        self.assertEqual(
            self.profile.public_location.coords, public_point(NEXT_CELL, self.profile.user_id).coords,
        )

    def test_without_a_point_there_are_no_coordinates(self):
        nobody_knows = self.worker('luz@test.com', None)
        rows = [self.client.get(f'/api/workers/{nobody_knows.pk}/').data]
        self.client.force_authenticate(nobody_knows.user)
        rows.append(self.client.get('/api/workers/me/').data)
        for row in rows:
            self.assertEqual((row['latitude'], row['longitude']), (None, None))


class FillPublicLocationMigrationTests(TransactionTestCase):
    """La migración 0012 da su zona a los perfiles que ya tenían un punto"""

    migrate_from = [('users', '0011_alter_user_country_default')]
    migrate_to = [('users', '0012_workerprofile_public_location')]

    def tearDown(self):
        # Dejar la base en el último estado para el resto de tests
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_profiles_that_already_had_a_point_get_their_area(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        old_apps = executor.loader.project_state(self.migrate_from).apps
        old_user, old_profile = (old_apps.get_model('users', name) for name in ('User', 'WorkerProfile'))
        with_point, without_point = (
            old_profile.objects.create(
                user=old_user.objects.create(email=f'{name}@test.com', password='x', role='WORKER'), location=location,
            )
            for name, location in (('ines', MARKED), ('luz', None))
        )

        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_to)
        profiles = executor.loader.project_state(self.migrate_to).apps.get_model('users', 'WorkerProfile').objects
        filled = profiles.get(pk=with_point.pk)
        self.assertEqual(filled.location.coords, MARKED.coords)
        self.assertEqual(filled.public_location.coords, public_point(MARKED, with_point.user_id).coords)
        self.assertIsNone(profiles.get(pk=without_point.pk).public_location)
