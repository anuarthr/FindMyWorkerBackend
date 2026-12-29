"""
Tests de lo que las órdenes dejan en el registro del servidor: cada persona sale con el número
de su cuenta, nunca con su correo. Los del chat están en test_chat_consumer.py.
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APITestCase

from orders.models import ServiceOrder, WorkHoursLog
from users.models import WorkerProfile

User = get_user_model()

# Números que ningún perfil ni orden llega a tener en las pruebas: el que se escribe es el de la cuenta.
CLIENT, WORKER, OTHER_WORKER, WITHOUT_PROFILE = range(900_001, 900_005)


class OrderLogTests(APITestCase):

    def setUp(self):
        cache.clear()
        customer = self._account(CLIENT, 'cliente@example.com')
        self.profile = self._worker(WORKER, 'trabajador@example.com')
        other_profile = self._worker(OTHER_WORKER, 'otro@example.com')
        self._account(WITHOUT_PROFILE, 'sin-perfil@example.com')
        User.objects.filter(pk=WITHOUT_PROFILE).update(role='WORKER')
        self.pending, self.order, self.other_order = (
            ServiceOrder.objects.create(client=customer, worker=profile, description='Pintar la sala', status=status)
            for profile, status in (
                (self.profile, 'PENDING'), (self.profile, 'ACCEPTED'), (other_profile, 'ACCEPTED'),
            )
        )
        # El otro trabajador también contrata: aquí es el cliente.
        self.hired_order = ServiceOrder.objects.create(
            client=other_profile.user, worker=self.profile, description='Pintar el patio', status='ACCEPTED'
        )
        self.hours = WorkHoursLog.objects.create(
            service_order=self.order, date=timezone.localdate() - timedelta(days=1), hours=Decimal('3')
        )

    def _account(self, number, email, **fields):
        return User.objects.create_user(id=number, email=email, password=None, **fields)

    def _worker(self, number, email):
        profile = WorkerProfile.objects.get(user=self._account(number, email, role='WORKER'))
        profile.hourly_rate = Decimal('40000')
        profile.is_verified = True
        profile.save()
        return profile

    def test_each_line_names_the_account_by_its_number(self):
        order = f'/api/orders/{self.order.pk}'
        approval = f'{order}/work-hours/{self.hours.pk}/approve/'
        metrics = '/api/orders/workers/me/metrics/'
        today = {'date': str(timezone.localdate()), 'hours': '2'}
        for account, method, url, data, status, line in (
            (CLIENT, 'post', '/api/orders/', {'worker': self.profile.pk, 'description': 'Cambiar el grifo'}, 201,
             f'created by user {CLIENT} for worker user {WORKER}'),
            (CLIENT, 'get', '/api/orders/list/?status=pending', None, 200,
             f'User {CLIENT} filtered orders by status: pending'),
            (WORKER, 'patch', f'/api/orders/{self.pending.pk}/status/', {'status': 'ACCEPTED'}, 200,
             f'updated from PENDING to ACCEPTED by user {WORKER}'),
            (WORKER, 'post', f'{order}/work-hours/', {'service_order': self.order.pk, **today}, 201,
             f'created for order {self.order.pk} by user {WORKER}: 2'),
            (OTHER_WORKER, 'post', f'/api/orders/{self.hired_order.pk}/work-hours/',
             {'service_order': self.other_order.pk, **today}, 403,
             f'User {OTHER_WORKER} attempted to log hours on order {self.hired_order.pk}'),
            (OTHER_WORKER, 'get', f'{order}/work-hours/', None, 403,
             f'User {OTHER_WORKER} attempted to access the hours of order {self.order.pk}'),
            (WORKER, 'post', approval, {'approved': True}, 403,
             f'User {WORKER} attempted to approve hours on order {self.order.pk}'),
            (CLIENT, 'post', approval, {'approved': True}, 200,
             f'Hours #{self.hours.pk} approved by user {CLIENT}. '),
            (OTHER_WORKER, 'get', f'{order}/price-summary/', None, 403,
             f'User {OTHER_WORKER} attempted to access price summary for order {self.order.pk}'),
            (OTHER_WORKER, 'get', f'{order}/messages/', None, 403,
             f'User {OTHER_WORKER} attempted to access messages for order {self.order.pk}'),
            (WORKER, 'get', f'{order}/messages/', None, 200,
             f'messages for order {self.order.pk} by user {WORKER}'),
            (WORKER, 'post', f'{order}/chat/mark-read/', None, 200,
             f'messages as read in order {self.order.pk} for user {WORKER}'),
            (CLIENT, 'get', f'/api/orders/workers/{self.profile.pk}/reviews/', None, 200,
             f'reviews for worker {self.profile.pk} by user {CLIENT}'),
            (CLIENT, 'get', f'/api/reviews/?worker={self.profile.pk}', None, 200,
             f'reviews for worker {self.profile.pk} (total: 0) by user {CLIENT}'),
            (CLIENT, 'get', metrics, None, 403,
             f'User {CLIENT} with role CLIENT attempted to access worker metrics'),
            (WORKER, 'get', metrics, None, 200,
             f'Metrics generated for worker user {WORKER}'),
            (WITHOUT_PROFILE, 'get', metrics, None, 404,
             f'Worker profile not found for user {WITHOUT_PROFILE}'),
            (WORKER, 'get', '/api/orders/workers/me/completed-without-portfolio/', None, 200,
             f'Worker user {WORKER} retrieved 0 completed orders without portfolio'),
        ):
            with self.subTest(line):
                self.client.force_authenticate(User.objects.get(pk=account))
                with self.assertLogs('orders', 'DEBUG') as log:
                    response = getattr(self.client, method)(url, data, format='json')

                self.assertEqual(response.status_code, status, response.content)
                written = '\n'.join(log.output)
                self.assertIn(line, written)
                self.assertNotIn('@', written)
