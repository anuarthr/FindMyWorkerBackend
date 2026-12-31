"""
Tests del WebSocket del chat de una orden (ws/chat/{id}/).

Cubre:
- Cada rechazo acepta la conexión y la cierra con su código (4001, 4003, 4004 o
  4005): si se cierra sin aceptar, al navegador no le llega el código
- Una conexión rechazada no escribe, no entra en el grupo de la orden ni recibe
  datos de ella
- Quien participa en la orden recibe la confirmación, envía y recibe
- Si un mensaje falla, quien lo escribió lee qué hacer, y la causa queda en el registro
- Los avisos van en el idioma que pide el navegador al conectar
- El registro del servidor nombra cada cuenta por su número, nunca por su correo
"""
import json
from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import patch

from channels.layers import InMemoryChannelLayer, get_channel_layer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.test import TransactionTestCase, override_settings
from rest_framework_simplejwt.tokens import AccessToken

from orders.middleware import JWTAuthMiddleware
from orders.models import Message, ServiceOrder
from orders.routing import websocket_urlpatterns
from users.models import WorkerProfile

User = get_user_model()

# La pila de core/asgi.py, sin importar ese módulo: al cargarse entrena el buscador.
application = JWTAuthMiddleware(URLRouter(websocket_urlpatterns))

# Segundos de espera por cada respuesta. Solo se agotan cuando la prueba falla.
TIMEOUT = 5


# TransactionTestCase y no TestCase: Channels llama a close_old_connections() con cada
# mensaje, y dentro de la transacción de TestCase eso cierra la conexión a la base.
@override_settings(CHANNEL_LAYERS={'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}})
class ChatConsumerTests(TransactionTestCase):

    def setUp(self):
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
        self.order, completed, cancelled = (
            ServiceOrder.objects.create(
                client=self.client_user,
                worker=worker_profile,
                description='Pintar la fachada',
                status=status,
            )
            for status in ('ACCEPTED', 'COMPLETED', 'CANCELLED')
        )
        self.missing_order_id = cancelled.id + 1
        # (caso, ruta, código de cierre)
        self.rejections = [
            ('sin token', f'/ws/chat/{self.order.id}/', 4001),
            ('token inválido', f'/ws/chat/{self.order.id}/?token=esto-no-es-un-token', 4001),
            ('persona ajena a la orden', self._path(self.order.id, self.outsider), 4003),
            ('orden que no existe', self._path(self.missing_order_id, self.client_user), 4004),
            ('orden completada', self._path(completed.id, self.client_user), 4005),
            ('orden cancelada', self._path(cancelled.id, self.worker_user), 4005),
        ]

    def _path(self, order_id, user):
        return f'/ws/chat/{order_id}/?token={AccessToken.for_user(user)}'

    @asynccontextmanager
    async def _connection(self, path, **headers):
        """
        Una conexión que siempre termina, también si la prueba falla: con un consumidor
        a medias, la prueba se queda colgada en vez de fallar.
        """
        communicator = WebsocketCommunicator(application, path, **headers)
        try:
            yield communicator
        finally:
            await communicator.disconnect(timeout=TIMEOUT)

    async def _join(self, communicator, role):
        """Conecta a un participante y comprueba la confirmación que recibe."""
        accepted, _ = await communicator.connect(TIMEOUT)
        self.assertTrue(accepted)
        self.assertEqual(await communicator.receive_json_from(TIMEOUT), {
            'type': 'connection_established',
            'message': f'Conectado al chat de la orden #{self.order.id}',
            'order_id': self.order.id,
            'user_role': role,
        })

    async def test_each_rejection_accepts_and_closes_with_its_code(self):
        for case, path, code in self.rejections:
            with self.subTest(case):
                async with self._connection(path) as communicator:
                    accepted, _ = await communicator.connect(TIMEOUT)

                    self.assertTrue(accepted, 'se cerró sin aceptar: el navegador no ve el código')
                    closing = await communicator.receive_output(TIMEOUT)
                    self.assertEqual(closing, {'type': 'websocket.close', 'code': code})
                    self.assertTrue(await communicator.receive_nothing())
                    self.assertEqual(get_channel_layer().groups, {})

    async def test_rejected_connection_cannot_write(self):
        for case, path, _ in self.rejections:
            with self.subTest(case):
                async with self._connection(path) as communicator:
                    # Un cliente que no espera: su mensaje ya está en la cola al rechazarlo.
                    await communicator.send_input({'type': 'websocket.connect'})
                    await communicator.send_json_to({'message': case})
                    for expected in ('websocket.accept', 'websocket.close'):
                        output = await communicator.receive_output(TIMEOUT)
                        self.assertEqual(output['type'], expected)
                    # Y otro tras el cierre: Daphne los entrega hasta que se corta la conexión.
                    await communicator.send_json_to({'message': case})

                self.assertFalse(await Message.objects.filter(content=case).aexists())

    async def test_rejected_connection_does_not_hear_the_chat(self):
        async with (
            self._connection(self._path(self.order.id, self.outsider)) as outsider,
            self._connection(self._path(self.order.id, self.client_user)) as customer,
        ):
            accepted, _ = await outsider.connect(TIMEOUT)
            self.assertTrue(accepted)
            await outsider.receive_output(TIMEOUT)  # el cierre

            await self._join(customer, 'cliente')
            await customer.send_json_to({'message': '¿A qué hora llegas?'})
            await customer.receive_json_from(TIMEOUT)

            self.assertTrue(await outsider.receive_nothing())

    async def test_participants_connect_send_and_receive(self):
        async with (
            self._connection(self._path(self.order.id, self.client_user)) as customer,
            self._connection(self._path(self.order.id, self.worker_user)) as worker,
        ):
            await self._join(customer, 'cliente')
            await self._join(worker, 'trabajador')

            await customer.send_json_to({'message': '¿A qué hora llegas?'})

            for communicator in (customer, worker):
                received = await communicator.receive_json_from(TIMEOUT)
                self.assertEqual(received['type'], 'chat_message')
                self.assertEqual(received['content'], '¿A qué hora llegas?')
                self.assertEqual(received['sender'], self.client_user.id)

        message = await Message.objects.aget()
        self.assertEqual(received['id'], message.id)
        self.assertEqual(message.content, '¿A qué hora llegas?')
        self.assertEqual(message.service_order_id, self.order.id)
        self.assertEqual(message.sender_id, self.client_user.id)

    async def test_a_message_that_fails_answers_what_to_do_and_the_chat_goes_on(self):
        """Falle al guardarlo o, ya guardado, al repartirlo"""
        failures = (
            ('sin base', 0, patch.object(Message.objects, 'create', side_effect=DatabaseError('sin base'))),
            ('sin reparto', 1, patch.object(InMemoryChannelLayer, 'group_send', side_effect=OSError('sin reparto'))),
        )
        async with self._connection(self._path(self.order.id, self.client_user)) as customer:
            await self._join(customer, 'cliente')
            for cause, saved, failure in failures:
                with self.subTest(cause):
                    with failure, self.assertLogs('orders.consumers', 'ERROR') as log:
                        await customer.send_json_to({'message': cause})
                        self.assertEqual(await customer.receive_json_from(TIMEOUT), {
                            'type': 'error',
                            'message': 'No pudimos enviar tu mensaje. '
                                       'Recarga la página y, si no aparece, escríbelo otra vez.',
                        })
                    self.assertEqual(str(log.records[0].exc_info[1]), cause)
                    self.assertEqual(await Message.objects.filter(content=cause).acount(), saved)

            await customer.send_json_to({'message': '¿A qué hora llegas?'})
            self.assertEqual((await customer.receive_json_from(TIMEOUT))['content'], '¿A qué hora llegas?')

    async def test_the_notices_follow_the_language_of_the_browser(self):
        path = self._path(self.order.id, self.client_user)
        async with self._connection(path, headers=[(b'accept-language', b'en-US,en;q=0.9,es;q=0.8')]) as customer:
            await customer.connect(TIMEOUT)
            welcome = await customer.receive_json_from(TIMEOUT)
            self.assertEqual(welcome['message'], f'Connected to the chat of order #{self.order.id}')
            await customer.send_json_to({'message': ' '})
            self.assertEqual(
                await customer.receive_json_from(TIMEOUT), {'type': 'error', 'message': "The message can't be empty"},
            )

    async def test_the_log_names_each_account_by_its_number(self):
        """Al rechazar a alguien, al entrar, al escribir y con cada mensaje que falla"""
        inactive = await User.objects.acreate(email='inactiva@test.com', is_active=False)
        with self.assertLogs('orders', 'DEBUG') as log:
            for path in (*(path for _, path, _ in self.rejections), self._path(self.order.id, inactive)):
                async with self._connection(path) as communicator:
                    await communicator.connect(TIMEOUT)
                    await communicator.receive_output(TIMEOUT)  # el cierre
            async with self._connection(self._path(self.order.id, self.client_user)) as customer:
                await self._join(customer, 'cliente')
                for text in (json.dumps({'message': ' '}), json.dumps({'message': 'a' * 5001}), 'no es JSON'):
                    await customer.send_to(text)
                    self.assertEqual((await customer.receive_json_from(TIMEOUT))['type'], 'error')
                with patch.object(Message.objects, 'create', side_effect=DatabaseError('sin base')):
                    await customer.send_json_to({'message': 'Hola'})
                    self.assertEqual((await customer.receive_json_from(TIMEOUT))['type'], 'error')
                await customer.send_json_to({'message': 'Hola'})
                message = (await customer.receive_json_from(TIMEOUT))['id']

        written = [record.getMessage() for record in log.records]
        client, outsider, order = self.client_user.pk, self.outsider.pk, self.order.pk
        for line in (
            f'Usuario inactivo intentó conectar: {inactive.pk}',
            'WebSocket scope actualizado con usuario: anónimo',
            f'Usuario autenticado correctamente: {outsider}',
            f'WebSocket scope actualizado con usuario: {outsider}',
            f'Usuario {outsider} sin permisos para orden {order}',
            f'Usuario {client} intentó conectar a orden inexistente: {self.missing_order_id}',
            f'Usuario {client} (cliente) conectado a orden {order}',
            f'Usuario {client} intentó enviar mensaje vacío',
            f'Usuario {client} intentó enviar mensaje demasiado largo (5001 caracteres)',
            f'Error de JSON del usuario {client}: Expecting value: line 1 column 1 (char 0)',
            f'Error al procesar mensaje del usuario {client}: sin base',
            f'Mensaje #{message} creado por usuario {client} en orden {order}',
            f'Usuario {client} desconectado de orden {order} (código: 1000)',
        ):
            with self.subTest(line):
                self.assertIn(line, written)
        self.assertNotIn('@', '\n'.join(written))
