"""
Tests de lo que enseñan las órdenes de la demo pública: que cuadren y que se pueda probar cada paso.

Cubre:
- El precio de cada orden es el de sus horas aprobadas, a la tarifa que se congeló al aceptarla
- Las fechas van en orden: registro, solicitud, días de trabajo, cierre y reseña. Ninguna es del día
  de la siembra, y las de Ana se reparten en los últimos meses
- Hay una orden para cada paso, hecho aquí con la API como lo haría un visitante: aprobar horas, pagar,
  terminar, reseñar y aceptar una solicitud
- Las reglas de «¿Qué acordamos?» encuentran en cada chat lo que se acordó, y coincide con la orden
- Cada chat tiene sus mensajes, y solo el último queda sin leer
"""
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.core.cache import cache
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from agreements import rules
from agreements.answers import conversation_of
from orders.models import Message, Review, ServiceOrder, WorkHoursLog
from users.demo_people import MORE_CLIENTS
from users.management.commands.seed_demo import DEMO_CLIENT_EMAIL, WORKERS
from users.models import PortfolioItem, User

ACTIVE = ('ACCEPTED', 'IN_ESCROW')
CARLOS, LUCIA, MIGUEL = (worker['email'] for worker in WORKERS)


class DemoOrdersTests(APITestCase):

    @classmethod
    def setUpClass(cls):
        media = cls.enterClassContext(tempfile.TemporaryDirectory(prefix='fmw-demo-orders-'))
        cls.enterClassContext(override_settings(MEDIA_ROOT=media))
        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        # Recién pasada la medianoche, que es el peor momento: algo con fecha de hoy estaría en el futuro.
        cls.seeded_at = timezone.localtime().replace(hour=0, minute=10, second=0, microsecond=0)
        with patch('django.utils.timezone.now', return_value=cls.seeded_at):
            call_command('seed_demo', stdout=StringIO())
        cls.today = cls.seeded_at.date()
        cls.ana = User.objects.get(email=DEMO_CLIENT_EMAIL)

    def setUp(self):
        cache.clear()

    # --- helpers --------------------------------------------------------------

    def _orders(self, **filters):
        orders = ServiceOrder.objects.select_related('client', 'worker__user').prefetch_related('work_hours')
        return orders.filter(**filters)

    def _order(self, email, order_status):
        """La única orden de ese trabajador en ese estado"""
        return self._orders(worker__user__email=email).get(status=order_status)

    def _listed(self, person):
        """Las órdenes de una persona como las recibe la web"""
        self.client.force_authenticate(user=person)
        return self.client.get('/api/orders/list/').data['results']

    def _change_status(self, person, order_id, new_status):
        self.client.force_authenticate(user=person)
        response = self.client.patch(f'/api/orders/{order_id}/status/', {'status': new_status}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return response.data

    # --- las cuentas ------------------------------------------------------------

    def test_every_price_is_the_one_of_its_approved_hours(self):
        for order in self._orders():
            with self.subTest(order=order.description):
                logs = order.work_hours.all()
                if order.status == 'PENDING':
                    self.assertEqual((len(logs), order.agreed_price, order.hourly_rate_snapshot), (0, None, None))
                    continue
                approved = sum(log.hours for log in logs if log.approved_by_client)
                self.assertGreater(approved, 0)
                self.assertEqual(order.hourly_rate_snapshot, order.worker.hourly_rate)
                self.assertEqual(order.agreed_price, approved * order.worker.hourly_rate)
                self.assertEqual(order.agreed_price, order.calculate_total_price())

    def test_the_hours_are_days_of_work(self):
        for log in WorkHoursLog.objects.select_related('service_order'):
            with self.subTest(order=log.service_order.description, date=log.date):
                self.assertTrue(0 < log.hours <= 8, log.hours)
                self.assertGreater(len(log.description), 10)
                # Lo que se terminó no tiene nada por aprobar.
                self.assertTrue(log.approved_by_client or log.service_order.status == 'ACCEPTED')

    # --- las fechas -------------------------------------------------------------

    def test_the_dates_of_every_order_go_in_order(self):
        for order in self._orders():
            with self.subTest(order=order.description):
                logs = order.work_hours.all()
                review = Review.objects.filter(service_order=order).first()
                # Ana se registra al sembrar: seed_demo --reset-on mira esa fecha para no repetir el reinicio.
                joined = [person.date_joined for person in (order.client, order.worker.user) if person != self.ana]
                steps = [
                    max(joined), order.created_at, *sorted(log.created_at for log in logs), order.updated_at,
                    *([review.created_at] if review else []), self.seeded_at,
                ]
                self.assertEqual(steps, sorted(steps))
                self.assertLess(timezone.localdate(steps[-2]), self.today)
                for log in logs:
                    self.assertEqual(timezone.localdate(log.created_at), log.date)
                    self.assertTrue(log.created_at <= log.updated_at <= order.updated_at)

    def test_only_ana_joined_with_the_demo(self):
        self.assertEqual(self.ana.date_joined, self.seeded_at)
        others = User.objects.exclude(pk=self.ana.pk)
        self.assertFalse(others.filter(date_joined__gte=self.seeded_at - timedelta(days=1)).exists())
        # «Nuevos esta semana» en el panel del administrador: Ana y los que esperan verificación.
        self.assertEqual(others.filter(date_joined__gte=self.seeded_at - timedelta(days=7)).count(), 2)

    def test_the_orders_of_ana_cover_the_last_months(self):
        ages = {
            order: (self.today - timezone.localdate(order.created_at)).days for order in self._orders(client=self.ana)
        }
        self.assertEqual(len(set(ages.values())), len(ages))
        self.assertTrue(90 <= max(ages.values()) <= 125, max(ages.values()))
        self.assertLessEqual(max(age for order, age in ages.items() if order.status in ACTIVE), 14)

    def test_the_photos_have_their_own_dates(self):
        items = PortfolioItem.objects.select_related('worker__user')
        days = [timezone.localdate(item.created_at) for item in items]
        self.assertEqual(len(set(days)), len(days))
        self.assertLess(max(days), self.today)
        for item in items:
            self.assertGreater(item.created_at, item.worker.user.date_joined)

    # --- un paso con cada orden ---------------------------------------------------

    def test_ana_approves_the_hours_that_are_left(self):
        [listed] = [order for order in self._listed(self.ana) if order['pending_hours']]
        self.assertEqual((listed['worker_name'], listed['status']), ('Carlos Ramírez', 'ACCEPTED'))
        self.assertGreater(Decimal(listed['agreed_price']), 0)

        [log] = WorkHoursLog.objects.filter(service_order=listed['id'], approved_by_client=False)
        response = self.client.post(
            f"/api/orders/{listed['id']}/work-hours/{log.id}/approve/", {'approved': True}, format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        expected = Decimal(listed['agreed_price']) + log.hours * Decimal(listed['worker_hourly_rate'])
        self.assertEqual(response.data['order_agreed_price'], expected)

    def test_ana_pays_the_work_that_is_ready(self):
        order = self._order(MIGUEL, 'ACCEPTED')
        [listed] = [each for each in self._listed(self.ana) if each['id'] == order.id]
        self.assertEqual(listed['pending_hours'], 0)

        self.assertEqual(self._change_status(self.ana, order.id, 'IN_ESCROW')['agreed_price'], listed['agreed_price'])

    def test_ana_finishes_the_work_that_is_paid(self):
        order = self._order(LUCIA, 'IN_ESCROW')
        [listed] = [each for each in self._listed(self.ana) if each['id'] == order.id]
        self.assertEqual(listed['pending_hours'], 0)

        self.assertEqual(self._change_status(self.ana, order.id, 'COMPLETED')['agreed_price'], listed['agreed_price'])

    def test_ana_reviews_the_work_that_has_no_review(self):
        [listed] = [
            order for order in self._listed(self.ana) if order['status'] == 'COMPLETED' and not order['has_review']
        ]

        response = self.client.post(
            f"/api/orders/{listed['id']}/review/",
            {'rating': 5, 'comment': 'La pared quedó como nueva.'}, format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)

    def test_carlos_answers_the_request_of_another_client(self):
        carlos = User.objects.get(email=CARLOS)
        for answer in ('ACCEPTED', 'CANCELLED'):
            with self.subTest(answer=answer):
                order = self._order(CARLOS, 'PENDING')
                self.assertIn(order.client.email, [client['email'] for client in MORE_CLIENTS])
                self._change_status(carlos, order.id, answer)
                ServiceOrder.objects.filter(pk=order.pk).update(status='PENDING')

    # --- los chats ----------------------------------------------------------------

    def test_the_rules_find_what_each_chat_agreed(self):
        """Y coincide con la orden: la tarifa, el primer día de trabajo y nada a medias"""
        for email, order_status, hour, materials in (
            (CARLOS, 'ACCEPTED', '08:00', 'client'),
            (LUCIA, 'IN_ESCROW', '09:00', 'apart'),
            (MIGUEL, 'ACCEPTED', '07:00', 'client'),
        ):
            with self.subTest(worker=email):
                order = self._order(email, order_status)
                reading = rules.read(conversation_of(order))
                self.assertEqual({(item.topic, item.status): item.value for item in reading.items}, {
                    ('price', 'agreed'): {'amounts': [int(order.hourly_rate_snapshot)], 'per': 'hour'},
                    ('date', 'agreed'): {'date': min(log.date for log in order.work_hours.all()).isoformat()},
                    ('time', 'agreed'): {'kind': 'at', 'hours': [hour]},
                    ('materials', 'agreed'): {'who': materials},
                })
                self.assertEqual((reading.refused, reading.lowered), ((), 0))

    @override_settings(CHAT_AGREEMENTS=False)
    def test_what_ana_sees_of_the_chat_with_carlos(self):
        order = self._order(CARLOS, 'ACCEPTED')
        self.client.force_authenticate(user=self.ana)

        answer = self.client.post(f'/api/orders/{order.id}/agreements/').data

        self.assertEqual((answer['source'], answer['anything_agreed']), ('rules', True))
        self.assertEqual((answer['pending'], answer['unclear']), ([], []))
        self.assertTrue(6 <= answer['messages_read'] <= 9)

    def test_each_chat_has_its_own_messages(self):
        written = list(Message.objects.values_list('content', flat=True))
        self.assertEqual(len(set(written)), len(written))
        self.assertEqual(
            set(Message.objects.values_list('service_order', flat=True)),
            set(ServiceOrder.objects.filter(client=self.ana, status__in=ACTIVE).values_list('pk', flat=True)),
        )

    def test_the_messages_go_in_order_and_only_the_last_one_waits(self):
        for order in self._orders(status__in=ACTIVE):
            with self.subTest(order=order.description):
                # La API los pagina por id.
                messages = list(order.messages.order_by('id'))
                moments = [order.created_at, *(message.timestamp for message in messages), self.seeded_at]
                self.assertEqual(moments, sorted(set(moments)))
                self.assertEqual([message.is_read for message in messages], [True] * (len(messages) - 1) + [False])

    def test_the_chat_badge_of_ana_comes_from_carlos(self):
        self.client.force_authenticate(user=self.ana)
        unread = self.client.get('/api/orders/chat/unread/').data
        self.assertEqual(unread, {
            'total': 1, 'orders': [{'order_id': self._order(CARLOS, 'ACCEPTED').id, 'unread_count': 1}],
        })
