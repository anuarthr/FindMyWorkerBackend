import logging

from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _
from rest_framework import permissions
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from orders.models import ServiceOrder

from .answers import RULES, answer, available
from .reading import AGREED, PROPOSED
from .throttles import AgreementsThrottle
from .values import TOPICS

logger = logging.getLogger(__name__)

NOTHING_AGREED = _('No encuentro ningún acuerdo en los mensajes leídos.')
ONLY_PROPOSALS = _('No encuentro ningún acuerdo en los mensajes leídos, solo propuestas.')

READ_BY = {
    True: _('Lo leyó un programa que busca frases conocidas y puede equivocarse'),
    False: _('Lo leyó un modelo de inteligencia artificial y puede equivocarse'),
}
NOTICE = _('{read_by}: comprueba cada dato en su mensaje. No cambia la orden, y su precio sale de las horas aprobadas.')


class AgreementsView(APIView):
    """
    What was agreed in the chat of an order. Only for its client and its worker.

    GET /api/orders/{id}/agreements/

    200: {"uses_model": true} if a model reads the chat, with the personal data that it
    recognises hidden. The web asks it before, to tell the person. A spent quota does not
    count: it passes, and the POST says who read the chat.

    POST /api/orders/{id}/agreements/

    Without a body. 200:
    {"anything_agreed": true, "message": "", "source": "model" | "rules",
     "items": [{"topic": "price" | "date" | "time" | "materials", "status": "agreed" | "proposed",
                "value": {...}, "proposed_by": "client" | "worker", "messages": [812, 815]}],
     "pending": ["materials"], "unclear": [{"topic": "time", "messages": [818]}],
     "messages_read": 8, "messages_total": 8, "notice": "..."}

    Each item cites, by id, messages of this chat, and the code has checked that its amount,
    its day or its hour is in them, and that an agreement has one of each person (reading.py).
    pending: the topics without an agreement, or with a later proposal that nobody has answered.
    unclear: what was read about a topic and the messages do not prove; its value is not shown.
    It is a POST because it can spend quota. It writes nothing: neither the order nor the chat
    change, and only a hash of the messages stays, with the answer, for a week.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get_throttles(self):
        # Opening the chat spends no quota: only the POST has a limit of its own.
        return [AgreementsThrottle()] if self.request.method == 'POST' else super().get_throttles()

    def get(self, request, pk):
        self.order(pk)
        return Response({'uses_model': available()})

    def post(self, request, pk):
        return Response(_body(answer(self.order(pk))))

    def order(self, pk):
        """The order, if the person takes part in it: the same rule as its messages."""
        order = get_object_or_404(ServiceOrder.objects.select_related('client', 'worker__user'), pk=pk)
        if self.request.user.pk not in (order.client_id, order.worker.user_id):
            logger.warning('User %s asked for the agreements of order %s without permissions', self.request.user.pk, pk)
            raise PermissionDenied(_('You do not have permission to access this chat.'))
        return order


def _body(result):
    items = result.reading.items
    agreed, proposed = ({item.topic for item in items if item.status == status} for status in (AGREED, PROPOSED))

    def ids(numbers):
        return [line.id for line in result.chat.cited(numbers)]

    return {
        'anything_agreed': bool(agreed),
        'message': '' if agreed else ONLY_PROPOSALS if proposed else NOTHING_AGREED,
        'source': 'rules' if result.source == RULES else 'model',
        'items': [
            {
                'topic': item.topic, 'status': item.status, 'value': item.value, 'proposed_by': item.side,
                'messages': ids(item.messages),
            } for item in items
        ],
        'pending': [topic for topic in TOPICS if topic not in agreed or topic in proposed],
        'unclear': [{'topic': refused.topic, 'messages': ids(refused.messages)} for refused in result.reading.refused],
        'messages_read': len(result.chat.lines),
        'messages_total': result.chat.total,
        'notice': NOTICE.format(read_by=READ_BY[result.source == RULES]),
    }
