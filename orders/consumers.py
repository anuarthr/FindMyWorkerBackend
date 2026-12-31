import json
import logging
from channels.generic.websocket import WebsocketConsumer
from channels.db import database_sync_to_async
from channels.exceptions import StopConsumer
from asgiref.sync import async_to_sync
from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest
from django.utils import timezone, translation
from django.utils.translation import gettext_lazy as _
from .models import ServiceOrder, Message
from .serializers import MessageSerializer

# Configuración del logger
logger = logging.getLogger(__name__)


def requested_language(scope):
    """
    El idioma que pidió el navegador al conectar, con las mismas reglas que LocaleMiddleware,
    que no pasa por los WebSockets.
    """
    request = HttpRequest()
    request.META['HTTP_ACCEPT_LANGUAGE'] = dict(scope['headers']).get(b'accept-language', b'').decode('latin-1')
    return translation.get_language_from_request(request)


class ChatConsumer(WebsocketConsumer):
    """
    Consumer para manejar conexiones WebSocket del chat en tiempo real.
    
    URL: ws://localhost:8000/ws/chat/{order_id}/?token=<jwt_access_token>
    
    Protocolo:
    - Cliente envía: {"message": "Texto del mensaje"}
    - Servidor broadcast: {"id": 123, "sender": 6, "sender_name": "María", "content": "...", "timestamp": "..."}
    """
    
    def connect(self):
        """
        Maneja la conexión inicial del WebSocket.
        Valida autenticación y permisos; si algo falla, la rechaza con su código.
        
        Códigos de cierre:
        - 4001: Usuario no autenticado
        - 4003: Usuario sin permisos para esta orden
        - 4004: Orden no encontrada
        - 4005: Orden en estado no válido para chat
        """
        self.user = self.scope['user']
        self.order_id = self.scope['url_route']['kwargs']['order_id']
        self.room_group_name = f'chat_{self.order_id}'
        self.language = requested_language(self.scope)
        
        # Validar autenticación
        if isinstance(self.user, AnonymousUser) or not self.user.is_authenticated:
            logger.warning(f"Intento de conexión anónima a orden {self.order_id}")
            self._reject(4001)
        
        # Validar existencia de la orden
        try:
            self.order = ServiceOrder.objects.select_related(
                'client', 'worker', 'worker__user'
            ).get(id=self.order_id)
        except ServiceOrder.DoesNotExist:
            logger.warning(f"Usuario {self.user.pk} intentó conectar a orden inexistente: {self.order_id}")
            self._reject(4004)
        except ValueError:
            logger.error(f"ID de orden inválido: {self.order_id}")
            self._reject(4004)
        
        # Validar permisos del usuario
        is_client = self.user == self.order.client
        is_worker = self.user == self.order.worker.user
        
        if not (is_client or is_worker):
            logger.warning(
                f"Usuario {self.user.pk} sin permisos para orden {self.order_id}"
            )
            self._reject(4003)
        
        # Validar estado de la orden
        if self.order.status in ['CANCELLED', 'COMPLETED']:
            logger.info(
                f"Intento de conexión a orden {self.order_id} con estado {self.order.status}"
            )
            self._reject(4005)
        
        # Agregar usuario al grupo de chat
        async_to_sync(self.channel_layer.group_add)(
            self.room_group_name,
            self.channel_name
        )
        
        # Aceptar conexión
        self.accept()
        
        # Enviar mensaje de confirmación
        role = "cliente" if is_client else "trabajador"
        logger.info(f"Usuario {self.user.pk} ({role}) conectado a orden {self.order_id}")
        
        with translation.override(self.language):
            self.send(text_data=json.dumps({
                'type': 'connection_established',
                'message': _('Conectado al chat de la orden #%(order_id)s') % {'order_id': self.order_id},
                'order_id': self.order_id,
                'user_role': role
            }))
    
    def _reject(self, code):
        """
        Rechaza la conexión y le dice al navegador por qué, con el código de cierre.

        Hay que aceptarla primero: si se cierra sin aceptar, Daphne responde un 403 y
        el navegador solo ve un cierre 1006. Pero quien está aceptado puede enviar
        mensajes aunque el cierre ya haya salido, y `receive` los guardaría sin volver
        a mirar los permisos. Por eso el consumidor termina aquí: no queda quien los lea.

        Args:
            code (int): Código de cierre

        Raises:
            StopConsumer: Siempre; lo que siga a la llamada no se ejecuta
        """
        self.accept()
        self.close(code=code)
        raise StopConsumer()

    def disconnect(self, close_code):
        """
        Maneja la desconexión del WebSocket.
        Remueve usuario del grupo y registra la desconexión.
        
        Args:
            close_code (int): Código de cierre de la conexión
        """
        if hasattr(self, 'room_group_name'):
            async_to_sync(self.channel_layer.group_discard)(
                self.room_group_name,
                self.channel_name
            )
            
            if hasattr(self, 'user') and hasattr(self, 'order_id'):
                logger.info(
                    f"Usuario {self.user.pk} desconectado de orden {self.order_id} "
                    f"(código: {close_code})"
                )
    
    def _send_error(self, text):
        """
        Avisa a quien escribió, en el idioma que pidió su navegador.

        Args:
            text (str): Texto marcado para traducir
        """
        with translation.override(self.language):
            self.send(text_data=json.dumps({'type': 'error', 'message': str(text)}))

    def receive(self, text_data):
        """
        Recibe mensaje del cliente WebSocket.
        Valida, guarda en BD y hace broadcast al grupo.
        
        Args:
            text_data (str): Datos JSON con el mensaje
        """
        try:
            data = json.loads(text_data)
            message_content = data.get('message', '').strip()
            
            # Validar que el mensaje no esté vacío
            if not message_content:
                logger.warning(f"Usuario {self.user.pk} intentó enviar mensaje vacío")
                self._send_error(_('El mensaje no puede estar vacío'))
                return
            
            # Validar longitud del mensaje
            if len(message_content) > 5000:
                logger.warning(
                    f"Usuario {self.user.pk} intentó enviar mensaje demasiado largo "
                    f"({len(message_content)} caracteres)"
                )
                self._send_error(_('El mensaje no puede exceder 5000 caracteres'))
                return
            
            # Crear mensaje en la base de datos
            message = Message.objects.create(
                service_order=self.order,
                sender=self.user,
                content=message_content
            )
            
            logger.info(
                f"Mensaje #{message.id} creado por usuario {self.user.pk} en orden {self.order_id}"
            )
            
            # Serializar mensaje para envío
            serializer = MessageSerializer(message)
            
            # Broadcast al grupo
            async_to_sync(self.channel_layer.group_send)(
                self.room_group_name,
                {
                    'type': 'chat_message',
                    'message': serializer.data
                }
            )
        
        except json.JSONDecodeError as e:
            logger.error(f"Error de JSON del usuario {self.user.pk}: {str(e)}")
            self._send_error(_('Formato JSON inválido'))
        except Exception as e:
            logger.error(
                f"Error al procesar mensaje del usuario {self.user.pk}: {str(e)}",
                exc_info=True
            )
            # Pudo guardarse y fallar después, al repartirlo: escribirlo otra vez sin mirar
            # lo duplicaría.
            self._send_error(_(
                'No pudimos enviar tu mensaje. '
                'Recarga la página y, si no aparece, escríbelo otra vez.'
            ))
    
    def chat_message(self, event):
        """
        Recibe mensaje del grupo y lo envía al WebSocket del cliente.
        
        Args:
            event (dict): Evento con el mensaje a enviar
        """
        message = event['message']
        
        # Enviar mensaje al cliente WebSocket
        self.send(text_data=json.dumps({
            'type': 'chat_message',
            **message
        }))
        
        logger.debug(f"Mensaje #{message.get('id')} enviado a cliente en orden {self.order_id}")
