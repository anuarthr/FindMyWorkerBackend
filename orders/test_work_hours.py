"""
Tests de integridad de las horas y del precio de una orden.

Cubre:
- Al aceptar la orden se congela la tarifa por hora del trabajador
- El precio usa la tarifa congelada aunque el trabajador suba la suya
- Solo el trabajador edita o borra sus horas, y solo si no están aprobadas
- El cliente no edita ni borra horas del trabajador
- Revocar una aprobación baja el precio
- Con la orden cerrada, aprobar horas responde 400 (antes respondía 500)
- Las horas de una orden solo las ven y las registran sus participantes
- Un segundo registro del mismo día es un error de la fecha, también si llegan los dos a la vez
- La fecha de las horas se valida con la fecha local de Bogotá
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from orders.models import ServiceOrder, WorkHoursLog
from orders.serializers import WorkHoursLogSerializer
from users.models import WorkerProfile

User = get_user_model()

RATE = Decimal('40000.00')


class WorkHoursIntegrityTests(APITestCase):

    def setUp(self):
        cache.clear()
        self.client_user = User.objects.create_user(
            email='cliente@test.com', password='password123', role='CLIENT'
        )
        self.worker_user = User.objects.create_user(
            email='worker@test.com', password='password123', role='WORKER'
        )
        self.worker_profile = WorkerProfile.objects.get(user=self.worker_user)
        self.worker_profile.hourly_rate = RATE
        self.worker_profile.is_verified = True
        self.worker_profile.save()
        self.order = ServiceOrder.objects.create(
            client=self.client_user,
            worker=self.worker_profile,
            description='Arreglar la ducha',
            status='PENDING',
        )
        self.today = timezone.localdate()

    # --- helpers --------------------------------------------------------------

    def _accept(self):
        self.client.force_authenticate(user=self.worker_user)
        response = self.client.patch(
            f'/api/orders/{self.order.id}/status/', {'status': 'ACCEPTED'}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.order.refresh_from_db()

    def _log(self, hours, days_ago=0, approved=False):
        log = WorkHoursLog.objects.create(
            service_order=self.order,
            date=self.today - timedelta(days=days_ago),
            hours=Decimal(str(hours)),
        )
        if approved:
            log.approved_by_client = True
            log.save(update_fields=['approved_by_client', 'updated_at'])
        return log

    def _hours_url(self, log, suffix=''):
        return f'/api/orders/{self.order.id}/work-hours/{log.id}/{suffix}'

    def _approve(self, log, approved=True):
        self.client.force_authenticate(user=self.client_user)
        return self.client.post(self._hours_url(log, 'approve/'), {'approved': approved}, format='json')

    # --- tarifa congelada -----------------------------------------------------

    def test_accepting_order_freezes_hourly_rate(self):
        self._accept()

        self.assertEqual(self.order.hourly_rate_snapshot, RATE)

    def test_price_uses_frozen_rate_after_worker_raises_rate(self):
        """Subir la tarifa no cambia el precio de una orden ya aceptada"""
        self._accept()
        self.worker_profile.hourly_rate = Decimal('90000.00')
        self.worker_profile.save()
        log = self._log(2)

        self.assertEqual(self._approve(log).status_code, status.HTTP_200_OK)
        self.order.refresh_from_db()
        self.assertEqual(self.order.agreed_price, Decimal('80000.00'))

        self.client.force_authenticate(user=self.client_user)
        response = self.client.patch(
            f'/api/orders/{self.order.id}/status/', {'status': 'COMPLETED'}, format='json'
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.order.refresh_from_db()
        self.assertEqual(self.order.agreed_price, Decimal('80000.00'))
        self.assertEqual(Decimal(response.data['worker_hourly_rate']), RATE)

    # --- quién puede tocar las horas -----------------------------------------

    def test_worker_cannot_edit_approved_hours(self):
        """Las horas aprobadas no se pueden subir antes de completar la orden"""
        self._accept()
        log = self._log(2, approved=True)
        self.client.force_authenticate(user=self.worker_user)

        response = self.client.patch(self._hours_url(log), {'hours': '10'}, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        log.refresh_from_db()
        self.assertEqual(log.hours, Decimal('2.00'))

    def test_worker_cannot_delete_approved_hours(self):
        self._accept()
        log = self._log(2, approved=True)
        self.client.force_authenticate(user=self.worker_user)

        response = self.client.delete(self._hours_url(log))

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(WorkHoursLog.objects.filter(pk=log.pk).exists())

    def test_worker_can_fix_pending_hours(self):
        self._accept()
        log = self._log(2)
        self.client.force_authenticate(user=self.worker_user)

        patch_response = self.client.patch(self._hours_url(log), {'hours': '3'}, format='json')
        delete_response = self.client.delete(self._hours_url(log))

        self.assertEqual(patch_response.status_code, status.HTTP_200_OK)
        self.assertEqual(delete_response.status_code, status.HTTP_204_NO_CONTENT)

    def test_client_cannot_edit_or_delete_worker_hours(self):
        self._accept()
        log = self._log(2)
        self.client.force_authenticate(user=self.client_user)

        patch_response = self.client.patch(self._hours_url(log), {'hours': '1'}, format='json')
        delete_response = self.client.delete(self._hours_url(log))

        self.assertEqual(patch_response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(delete_response.status_code, status.HTTP_403_FORBIDDEN)
        log.refresh_from_db()
        self.assertEqual(log.hours, Decimal('2.00'))

    # --- aprobación y precio --------------------------------------------------

    def test_revoking_approval_lowers_the_price(self):
        self._accept()
        first = self._log(2, days_ago=1)
        second = self._log(3)
        self._approve(first)
        self._approve(second)
        self.order.refresh_from_db()
        self.assertEqual(self.order.agreed_price, Decimal('200000.00'))

        response = self._approve(second, approved=False)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.order.refresh_from_db()
        self.assertEqual(self.order.agreed_price, Decimal('80000.00'))

    def test_closed_order_hours_cannot_be_approved(self):
        """Antes respondía 500 por la ValidationError del modelo"""
        self._accept()
        log = self._log(2)
        ServiceOrder.objects.filter(pk=self.order.pk).update(status='COMPLETED')

        response = self._approve(log)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        log.refresh_from_db()
        self.assertFalse(log.approved_by_client)

    # --- quién entra --------------------------------------------------------------

    def test_only_the_participants_reach_the_hours_of_an_order(self):
        self._accept()
        log = self._log(2)
        other_client = User.objects.create_user(
            email='otra@test.com', password='password123', role='CLIENT'
        )
        other_worker = User.objects.create_user(
            email='otro@test.com', password='password123', role='WORKER'
        )
        list_url = f'/api/orders/{self.order.id}/work-hours/'
        body = {'service_order': self.order.id, 'date': self.today.isoformat(), 'hours': '4'}

        for user in (self.client_user, self.worker_user):
            with self.subTest(participant=user.role):
                self.client.force_authenticate(user=user)
                self.assertContains(self.client.get(list_url), f'"id":{log.id},')
                self.assertContains(self.client.get(self._hours_url(log)), f'"id":{log.id},')

        for user in (other_client, other_worker):
            self.client.force_authenticate(user=user)
            for name, response in {
                'list': self.client.get(list_url),
                'detail': self.client.get(self._hours_url(log)),
                'create': self.client.post(list_url, body, format='json'),
                'approve': self.client.post(
                    self._hours_url(log, 'approve/'), {'approved': True}, format='json'
                ),
            }.items():
                with self.subTest(outsider=user.role, request=name):
                    self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get(list_url).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_the_hours_of_an_order_that_does_not_exist(self):
        self.client.force_authenticate(user=self.client_user)

        response = self.client.get(f'/api/orders/{self.order.id + 1}/work-hours/')

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    # --- un registro por día ------------------------------------------------------

    def test_a_second_record_of_the_same_day_is_an_error_of_the_date(self):
        """Antes contestaba el validador de DRF: un texto técnico, bajo non_field_errors"""
        self._accept()
        self._log(2)
        self.client.force_authenticate(user=self.worker_user)

        response = self.client.post(
            f'/api/orders/{self.order.id}/work-hours/',
            {'service_order': self.order.id, 'date': self.today.isoformat(), 'hours': '4'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.json(), {'date': [f'Ya existe un registro de horas para la fecha {self.today}.']}
        )
        self.assertEqual(self.order.work_hours.count(), 1)

    def test_a_record_saved_by_another_request_after_the_check(self):
        """Antes era un 500: validate() no vio el otro registro, y el modelo o la base de datos sí"""
        self._accept()
        self.client.force_authenticate(user=self.worker_user)
        validate = WorkHoursLogSerializer.validate

        def and_then_the_other_request(serializer, data):
            data = validate(serializer, data)
            self._log(2)
            return data

        for seen_by, full_clean in (('model', WorkHoursLog.full_clean), ('database', lambda log: None)):
            with (
                self.subTest(seen_by),
                mock.patch.object(WorkHoursLogSerializer, 'validate', and_then_the_other_request),
                mock.patch.object(WorkHoursLog, 'full_clean', full_clean),
            ):
                self.order.work_hours.all().delete()

                response = self.client.post(
                    f'/api/orders/{self.order.id}/work-hours/',
                    {'service_order': self.order.id, 'date': self.today.isoformat(), 'hours': '4'},
                    format='json',
                )

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(
                    response.json(), {'date': [f'Ya existe un registro de horas para la fecha {self.today}.']}
                )
                self.assertEqual(self.order.work_hours.get().hours, 2)

    def test_the_order_and_the_date_are_required(self):
        self._accept()
        self.client.force_authenticate(user=self.worker_user)
        body = {'service_order': self.order.id, 'date': self.today.isoformat(), 'hours': '4'}

        for field in ('service_order', 'date'):
            with self.subTest(field):
                response = self.client.post(
                    f'/api/orders/{self.order.id}/work-hours/',
                    {key: value for key, value in body.items() if key != field},
                    format='json',
                )

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(
                    {key: [error.code for error in errors] for key, errors in response.data.items()},
                    {field: ['required']},
                )

    # --- fecha local ------------------------------------------------------------

    def test_hours_for_local_today_are_accepted(self):
        self._accept()
        self.client.force_authenticate(user=self.worker_user)

        response = self.client.post(
            f'/api/orders/{self.order.id}/work-hours/',
            {
                'service_order': self.order.id,
                'date': self.today.isoformat(),
                'hours': '4',
                'description': 'Cambio de tubería',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_future_hours_are_rejected(self):
        self._accept()
        self.client.force_authenticate(user=self.worker_user)

        response = self.client.post(
            f'/api/orders/{self.order.id}/work-hours/',
            {
                'service_order': self.order.id,
                'date': (self.today + timedelta(days=1)).isoformat(),
                'hours': '4',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('date', response.data)


@skipUnlessDBFeature('test_db_allows_multiple_connections')
class SameDayAtTheSameTimeTests(TransactionTestCase):
    """Dos peticiones, cada una con su conexión: necesita PostgreSQL"""

    def test_one_is_saved_and_the_other_is_an_error_of_the_date(self):
        customer, worker = (
            User.objects.create_user(email=f'{role}@test.com', password='password123', role=role)
            for role in ('CLIENT', 'WORKER')
        )
        order = ServiceOrder.objects.create(
            client=customer, worker=WorkerProfile.objects.get(user=worker), description='Pintar', status='ACCEPTED',
        )
        today = timezone.localdate().isoformat()
        full_clean, both_have_looked = WorkHoursLog.full_clean, Barrier(2, timeout=10)

        def look_and_wait(log):
            full_clean(log)
            both_have_looked.wait()

        def post(_):
            client = APIClient()
            client.force_authenticate(worker)
            try:
                response = client.post(
                    f'/api/orders/{order.id}/work-hours/',
                    {'service_order': order.id, 'date': today, 'hours': '4'},
                    format='json',
                )
                return response.status_code, response.json()['date']
            finally:
                connection.close()  # si no, la base de pruebas no se puede borrar

        with mock.patch.object(WorkHoursLog, 'full_clean', look_and_wait), ThreadPoolExecutor(2) as pool:
            answers = sorted(pool.map(post, range(2)))

        self.assertEqual(
            answers, [(201, today), (400, [f'Ya existe un registro de horas para la fecha {today}.'])]
        )
        self.assertEqual(order.work_hours.count(), 1)


class FreezeRateMigrationTests(TransactionTestCase):
    """La migración 0008 congela la tarifa actual de las órdenes ya empezadas"""

    migrate_from = [
        ('orders', '0007_review_image'),
        ('users', '0009_alter_portfolioitem_image'),
    ]
    migrate_to = [('orders', '0008_serviceorder_hourly_rate_snapshot')]

    def tearDown(self):
        # Dejar la base en el último estado para el resto de tests
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_started_orders_keep_the_rate_they_were_priced_with(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        old_apps = executor.loader.project_state(self.migrate_from).apps
        OldUser = old_apps.get_model('users', 'User')
        OldWorkerProfile = old_apps.get_model('users', 'WorkerProfile')
        OldServiceOrder = old_apps.get_model('orders', 'ServiceOrder')

        client = OldUser.objects.create(email='cliente@test.com', password='x')
        worker_user = OldUser.objects.create(email='worker@test.com', password='x', role='WORKER')
        worker = OldWorkerProfile.objects.create(user=worker_user, hourly_rate=RATE)
        orders = {
            state: OldServiceOrder.objects.create(
                client=client, worker=worker, description=state, status=state
            ).pk
            for state in ['PENDING', 'ACCEPTED', 'IN_ESCROW', 'COMPLETED', 'CANCELLED']
        }

        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_to)
        new_apps = executor.loader.project_state(self.migrate_to).apps
        NewServiceOrder = new_apps.get_model('orders', 'ServiceOrder')

        for state in ['ACCEPTED', 'IN_ESCROW', 'COMPLETED']:
            with self.subTest(state=state):
                self.assertEqual(NewServiceOrder.objects.get(pk=orders[state]).hourly_rate_snapshot, RATE)
        for state in ['PENDING', 'CANCELLED']:
            with self.subTest(state=state):
                self.assertIsNone(NewServiceOrder.objects.get(pk=orders[state]).hourly_rate_snapshot)
