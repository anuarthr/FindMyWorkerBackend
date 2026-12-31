"""
Tests de los campos que resumen una orden: client_name, pending_hours y has_review.

Cubre:
- El cliente sale con su nombre, o con su correo si la cuenta no tiene nombre
- pending_hours suma solo las horas que faltan por aprobar, y vale 0 si no falta ninguna
- has_review dice si la orden ya tiene reseña
- Van en la lista, en el detalle, al crear la orden y al cambiar su estado, y nadie los escribe
- La lista hace las mismas consultas con una orden que con varias
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from orders.models import Review, ServiceOrder, WorkHoursLog

User = get_user_model()

LIST_URL = '/api/orders/list/'


class OrderSummaryFieldsTests(APITestCase):

    def setUp(self):
        cache.clear()
        self.ana = User.objects.create_user(
            email='ana@test.com', password='password123', role='CLIENT', first_name='Ana', last_name='Ruiz',
        )
        self.worker = self._worker('worker@test.com')
        self.client.force_authenticate(user=self.ana)

    # --- helpers --------------------------------------------------------------

    def _worker(self, email):
        profile = User.objects.create_user(email=email, password='password123', role='WORKER').worker_profile
        profile.hourly_rate = Decimal('40000.00')
        profile.is_verified = True
        profile.save()
        return profile

    def _order(self, client=None, worker=None, approved=(), pending=(), reviewed=False):
        """Una orden con un registro por cada número de horas, y terminada si tiene reseña"""
        order = ServiceOrder.objects.create(
            client=client or self.ana, worker=worker or self.worker, description='Arreglar la ducha', status='ACCEPTED',
        )
        logs = [(hours, True) for hours in approved] + [(hours, False) for hours in pending]
        for days_ago, (hours, is_approved) in enumerate(logs):
            WorkHoursLog.objects.create(
                service_order=order, date=timezone.localdate() - timedelta(days=days_ago),
                hours=Decimal(hours), approved_by_client=is_approved,
            )
        if approved:
            order.update_agreed_price()
        if reviewed:
            order.status = 'COMPLETED'
            order.save()
            Review.objects.create(service_order=order, rating=5, comment='Rápido y muy ordenado.')
        return order

    def _listed(self, order):
        response = self.client.get(LIST_URL)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return next(item for item in response.data['results'] if item['id'] == order.id)

    def _detail(self, order):
        response = self.client.get(f'/api/orders/{order.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.data

    # --- los tres campos ------------------------------------------------------

    def test_the_client_goes_by_name(self):
        nameless = User.objects.create_user(email='sin-nombre@test.com', password='password123', role='CLIENT')
        self.client.force_authenticate(user=self.worker.user)

        for person, expected in ((self.ana, 'Ana Ruiz'), (nameless, 'sin-nombre@test.com')):
            with self.subTest(expected=expected):
                order = self._order(client=person)
                self.assertEqual(self._listed(order)['client_name'], expected)
                self.assertEqual(self._detail(order)['client_name'], expected)

    def test_pending_hours_adds_only_what_is_not_approved(self):
        for approved, pending, expected in (
            ((), (), 0), (('2',), (), 0), (('2',), ('1.5',), 1.5), ((), ('1.5', '3.25'), 4.75),
        ):
            with self.subTest(approved=approved, pending=pending):
                order = self._order(approved=approved, pending=pending)
                self.assertEqual(self._listed(order)['pending_hours'], expected)
                self.assertEqual(self._detail(order)['pending_hours'], expected)

    def test_has_review(self):
        for reviewed in (False, True):
            with self.subTest(reviewed=reviewed):
                order = self._order(approved=('2',), reviewed=reviewed)
                self.assertIs(self._listed(order)['has_review'], reviewed)
                self.assertIs(self._detail(order)['has_review'], reviewed)

    # --- cuando la orden no sale de la lista ni del detalle ---------------------

    def test_a_new_order_brings_them_and_nobody_writes_them(self):
        response = self.client.post('/api/orders/', {
            'worker': self.worker.id, 'description': 'Cambiar la llave de paso',
            'client_name': 'Otra persona', 'pending_hours': 8, 'has_review': True,
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            [response.data[name] for name in ('client_name', 'pending_hours', 'has_review')], ['Ana Ruiz', 0, False],
        )

    def test_a_change_of_status_brings_them(self):
        order = self._order(approved=('2',), pending=('1.5',))

        response = self.client.patch(f'/api/orders/{order.id}/status/', {'status': 'COMPLETED'}, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [response.data[name] for name in ('status', 'client_name', 'pending_hours', 'has_review')],
            ['COMPLETED', 'Ana Ruiz', 1.5, False],
        )

    # --- consultas --------------------------------------------------------------

    def test_a_list_makes_the_same_queries_with_one_order_or_with_many(self):
        for number in range(4):
            self._order(
                worker=self._worker(f'worker{number}@test.com'), approved=('2',), pending=('1.5',), reviewed=number % 2,
            )
            with self.subTest(orders=number + 1), self.assertNumQueries(3):  # cuántas hay, la página y sus horas
                response = self.client.get(LIST_URL)
            self.assertEqual(len(response.data['results']), number + 1)

    def test_an_order_takes_two_queries(self):
        order = self._order(approved=('2',), pending=('1.5',), reviewed=True)

        with self.assertNumQueries(2):  # la orden con sus personas y su reseña, y sus horas
            self._detail(order)
