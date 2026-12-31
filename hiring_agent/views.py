from django.conf import settings
from django.http import Http404
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from . import memory, store
from .models import AgentConversation
from .serializers import AnswerSerializer, ConversationSerializer, MessageSerializer
from .service import answer
from .throttles import AgentThrottle
from .toolbox import DatabaseToolbox
from .transcript import transcript

BUSY = _('Todavía estoy contestando tu mensaje anterior. Espera unos segundos y vuelve a intentarlo.')


class AvailabilityView(APIView):
    """
    GET /api/agent/

    200: {"available": true | false}, with any session: whether the agent is on. The web asks for
    it each time a client comes in, to know if it can offer the agent. That is why this one, unlike
    the others, is not a 404 when it is off: the browser would show an error to everybody.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response({'available': settings.HIRING_AGENT_ENABLED})


class AgentView(APIView):
    """
    What the other three share: they need a session and HIRING_AGENT_ENABLED. Without the variable
    everything is a 404, also without a session, as if the agent were not there.

    A conversation of somebody else answers the same 404 as one that does not exist.
    """

    permission_classes = [permissions.IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        if not settings.HIRING_AGENT_ENABLED:
            raise Http404
        super().initial(request, *args, **kwargs)

    def get_throttles(self):
        # The model's quota and the rows are spent by what is sent; reading and deleting have the general limit.
        return [AgentThrottle()] if self.request.method == 'POST' else super().get_throttles()

    def handle_exception(self, exc):
        return super().handle_exception(Http404() if isinstance(exc, AgentConversation.DoesNotExist) else exc)


class ConversationsView(AgentView):
    """
    POST /api/agent/conversations/

    Starts a conversation. 201, with the same body as reading it, still without messages. There is no
    list of conversations: whoever starts one keeps its id.
    """

    def post(self, request):
        return Response(_conversation(store.start(request.user), []), status=status.HTTP_201_CREATED)


class ConversationView(AgentView):
    """
    GET /api/agent/conversations/<id>/

    200: {"id", "created_at", "updated_at", "busy", "messages": [{"role": "client" | "agent",
          "kind": "message" | "proposal", "text", "proposal"}]}

    What the person saw, with the workers as they are today. busy: a message is being answered.

    DELETE /api/agent/conversations/<id>/

    204, and none of its messages is left, also if one was being answered. What has no text stays until
    its own time: AgentTurnLog and the traces (docs/AGENT_API.md).
    """

    def get(self, request, conversation_id):
        row, conversation = store.read(conversation_id, request.user)
        memory.catch_up(conversation, DatabaseToolbox(request.user).workers(conversation.evidence.workers))
        return Response(_conversation(row, transcript(conversation)))

    def delete(self, request, conversation_id):
        store.delete(conversation_id, request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MessagesView(AgentView):
    """
    POST /api/agent/conversations/<id>/messages/

    Body: {"text": "Se me tapó el sanitario"} (1 to 1000 characters).

    200: {"kind": "message" | "proposal", "text", "proposal": null | {"description", "options":
          [{"worker": {...}, "reason", "reason_kept", "available", "meets", "review"}], "quality", "notice"},
          "source": "model" | "rules" | "guard", "fallback_reason"}
    409: {"detail", "code": "busy"}, when another message of the conversation is being answered.

    A proposal creates nothing. The person chooses, and the order is created as always, in
    POST /api/orders/ with worker = options[n].worker.id and description = proposal.description.
    It can take up to a minute.
    """

    def post(self, request, conversation_id):
        serializer = MessageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            answered = answer(conversation_id, request.user, serializer.validated_data['text'])
        except store.Busy:
            AgentConversation.objects.get(pk=conversation_id, client=request.user)  # 404, if it was deleted meanwhile
            return Response({'detail': BUSY, 'code': 'busy'}, status=status.HTTP_409_CONFLICT)
        return Response(AnswerSerializer(answered).data)


def _conversation(row, entries):
    return ConversationSerializer({
        'id': row.id,
        'created_at': row.created_at,
        'updated_at': row.updated_at,
        'busy': row.busy_until is not None and row.busy_until > timezone.now(),
        'messages': entries,
    }).data
