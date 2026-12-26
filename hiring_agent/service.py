"""
One message of a client in, what the agent answered out.

It puts together what the endpoint needs: the kept conversation (store.py), the workers
as they are today (memory.catch_up), the tools over the app's data (toolbox.py) and who
decides (gateway.py). As in «Cuéntame qué pasa», the answer never depends on the model:
the rules finish the turn and `fallback_reason` says why.
"""
import logging
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from . import memory, store, tracing
from .gateway import ModelThenRules, agent_model
from .loop import run_turn
from .models import AgentTurnLog
from .prompts import AGENT_PROMPT_VERSION
from .toolbox import DatabaseToolbox
from .tools import Proposal

logger = logging.getLogger(__name__)

DAY = timedelta(hours=24)
# Normal cases, not faults: there is no model, or no quota left for this turn.
EXPECTED_REASONS = frozenset({'disabled', 'no_key', 'not_recorded', 'person_limit', 'daily_limit', 'cooling_down'})
UNFINISHED = 'No pude terminar esta respuesta. Escríbeme otra vez, si quieres con otras palabras.'
# Messages of the client in a conversation. Each new one reads the whole log and works out its notes
# again, and that grows with it (docs/AGENT_API.md has the figures).
MAX_MESSAGES = 50
FULL = 'Esta conversación ya es muy larga. Empieza una nueva y cuéntame otra vez qué necesitas.'


@dataclass(frozen=True)
class Answer:
    text: str = ''
    proposal: Proposal | None = None  # with it, text is empty
    source: str = ''  # who finished the turn: 'model', 'rules' or 'guard'
    fallback_reason: str = ''  # why the rules did

    @property
    def kind(self):
        return 'proposal' if self.proposal else 'message'


def answer(conversation_id, client, text):
    """
    The answer to a message, with the conversation saved.

    From store.turn(): AgentConversation.DoesNotExist and store.Busy. Busy also when the
    conversation was deleted, or lost its turn, while this one was being answered.
    """
    with store.turn(conversation_id, client) as conversation:
        if len(conversation.starts) >= MAX_MESSAGES:
            return Answer(FULL, source='guard')
        toolbox = DatabaseToolbox(client)
        memory.catch_up(conversation, toolbox.workers(conversation.evidence.workers))
        model, reason = model_for(client)
        decider = ModelThenRules(conversation, model, reason)
        with tracing.turn_trace(conversation, conversation_id) as trace:
            turn = run_turn(text, decider, toolbox, conversation)
            # Nobody was asked: the message only had orders to the assistant (loop.run_turn).
            source = 'guard' if not turn.model_calls else 'rules' if decider.reason else 'model'
            reason = decider.reason if source == 'rules' else ''
            trace.set_attributes(tracing.ended(turn, conversation, source, reason))
        if reason and reason not in EXPECTED_REASONS:
            logger.warning('Agent: the model did not finish a turn (%s); the rules did', reason)
        # Before the conversation is saved: the requests are spent, whatever happens to it.
        AgentTurnLog.objects.create(
            user=client, source=source, fallback_reason=reason, kind=turn.kind, prompt_version=AGENT_PROMPT_VERSION,
            model_requests=model.requests if model else 0, prompt_tokens=turn.prompt_tokens,
            completion_tokens=turn.completion_tokens, latency_ms=turn.latency_ms,
        )
        if turn.kind == 'stopped':
            # Not even the rules could. It is kept too: a history in which nobody answered confuses the model.
            turn.text = UNFINISHED
            conversation.messages.append({'role': 'assistant', 'content': UNFINISHED})
    return Answer(turn.text, turn.proposal, source, reason)


def model_for(client, now=None):
    """The model for the next turn of that client or None, and why."""
    model, reason = agent_model()
    if model is None:
        return None, reason
    since = (now or timezone.now()) - DAY
    turns = AgentTurnLog.objects.filter(user=client, created_at__gt=since, model_requests__gt=0).count()
    if turns >= settings.HIRING_AGENT_DAILY_TURNS_PER_PERSON:
        return None, 'person_limit'
    return model, ''
