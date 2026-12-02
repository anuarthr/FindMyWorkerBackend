"""
Tests del historial del chat de una orden (GET /api/orders/{id}/messages/).

Cubre:
- Devuelve los mensajes más recientes, ordenados del más antiguo al más nuevo
- has_more y next_before permiten cargar páginas anteriores
- Límites de limit, before inválido y acceso solo para participantes
"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework import status
from rest_framework.test import APITestCase

from orders.models import Message, ServiceOrder
from users.models import WorkerProfile

User = get_user_model()


class ChatHistoryTests(APITestCase):

    def setUp(self):
        cache.clear()
        self.client_user = User.objects.create_user(
            email='cliente@test.com', password='password123', role='CLIENT'
        )
        self.worker_user = User.objects.create_user(
            email='worker@test.com', password='password123', role='WORKER'
        )
        self.outsider = User.objects.create_user(
            email='otro@test.com', password='password123', role='CLIENT'
        )
        worker_profile = WorkerProfile.objects.get(user=self.worker_user)
        worker_profile.hourly_rate = Decimal('40000.00')
        worker_profile.save()
        self.order = ServiceOrder.objects.create(
            client=self.client_user,
            worker=worker_profile,
            description='Pintar la fachada',
            status='ACCEPTED',
        )
        for number in range(1, 61):
            sender = self.client_user if number % 2 else self.worker_user
            Message.objects.create(
                service_order=self.order, sender=sender, content=f'Mensaje {number}'
            )
        self.url = f'/api/orders/{self.order.id}/messages/'
        self.client.force_authenticate(user=self.client_user)

    def _contents(self, response):
        return [message['content'] for message in response.data['messages']]

    def test_returns_latest_messages_oldest_first(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        contents = self._contents(response)
        self.assertEqual(len(contents), 50)
        self.assertEqual(contents[0], 'Mensaje 11')
        self.assertEqual(contents[-1], 'Mensaje 60')
        self.assertTrue(response.data['has_more'])
        self.assertEqual(response.data['total_messages'], 60)
        self.assertEqual(response.data['next_before'], response.data['messages'][0]['id'])

    def test_before_loads_the_previous_page(self):
        first_page = self.client.get(self.url)

        older = self.client.get(self.url, {'before': first_page.data['next_before']})

        self.assertEqual(older.status_code, status.HTTP_200_OK)
        self.assertEqual(self._contents(older), [f'Mensaje {n}' for n in range(1, 11)])
        self.assertFalse(older.data['has_more'])
        self.assertIsNone(older.data['next_before'])

    def test_limit_is_respected_and_clamped(self):
        five = self.client.get(self.url, {'limit': 5})
        too_small = self.client.get(self.url, {'limit': 0})
        too_big = self.client.get(self.url, {'limit': 1000})

        self.assertEqual(self._contents(five), [f'Mensaje {n}' for n in range(56, 61)])
        self.assertEqual(too_small.data['limit_applied'], 1)
        self.assertEqual(too_big.data['limit_applied'], 200)
        self.assertEqual(len(too_big.data['messages']), 60)
        self.assertFalse(too_big.data['has_more'])

    def test_invalid_before_returns_400(self):
        response = self.client.get(self.url, {'before': 'ayer'})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_outsider_cannot_read_the_chat(self):
        self.client.force_authenticate(user=self.outsider)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
