"""
Who decides in the app: the model of the agent's route and, when it cannot, the rules.

deciders.py has one model alone, which is what the evaluation measures. Here each call
goes through the gateway (ai_gateway: the quota, the pauses, the ledger), and a turn always
ends with an answer and on time: a model without a key, without quota or too slow leaves
the turn to RulesModel, as in «Cuéntame qué pasa».
"""
import json
from dataclasses import replace
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from ai_gateway.client import ProviderError, usage
from ai_gateway.gateway import MIN_ATTEMPT_SECONDS, NoAnswer, ask
from ai_gateway.routes import get_route
from ai_gateway.tokens import reserved_tokens
from ai_gateway.waiting import wait_for_room
from ai_traces import attributes as names
from ai_traces.spans import span

from .deciders import RulesModel, ToolCallingModel
from .loop import MAX_STEPS, Reply, ToolCall
from .memory import CONTEXT_TOKENS
from .tools import LOOK_AGAIN, is_shown

# For all the calls of a turn, with what it waits for the quota. The web waits 60 seconds and
# store.LEASE lasts 90: the rest is for the searches between calls and for the rules, if they
# have to finish.
MODEL_SECONDS = 40
# The model has the ones it was measured with: the longest scenario of the evaluation took it five.
MODEL_STEPS = MAX_STEPS
# Search, reviews, when the person asked for something only they tell, and propose.
RULES_STEPS = 3


def agent_model():
    """The model of the settings and, when there is none, why (as intake.providers.get_provider)."""
    if settings.LLM_PROVIDER != 'openai':
        # The recorded answers are the ones of «Cuéntame qué pasa»: there are none of the agent.
        return None, 'not_recorded' if settings.LLM_PROVIDER == 'simulated' else 'disabled'
    if settings.HIRING_AGENT_DAILY_REQUEST_LIMIT <= 0:
        return None, 'disabled'
    route = get_route('agent')
    return (GatewayModel(route), '') if route.deployments else (None, 'no_key')


class GatewayModel(ToolCallingModel):
    """The same request that was measured, sent by the gateway. For one turn: its time starts here."""

    # The route decides them (ai_gateway/routes.py).
    model = ''
    reasoning_effort = ''

    def __init__(self, route, seconds=MODEL_SECONDS, ledger=None, send=None, clock=timezone.now, sleep=None):
        self.route = route
        self.ledger = ledger
        self.send = send
        self.clock = clock
        self.sleep = sleep
        self.ends = clock() + timedelta(seconds=seconds)
        self.requests = 0  # the ones that reached a model, with or without an answer

    def post(self, body):
        body = {key: value for key, value in body.items() if key != 'model'}
        # Who writes quickly spends the minute's quota in a few messages, and the rules, which would
        # answer instead, do not understand «ese no»: some seconds more are worth it.
        wait_for_room(self.route, reserved_tokens(body), self.ends, self.ledger, self.clock, self.sleep)
        left = (self.ends - self.clock()).total_seconds()
        if left < MIN_ATTEMPT_SECONDS:
            raise ProviderError('timeout', 'the turn has no time left for the model')
        route = replace(self.route, deadline=min(self.route.deadline, left))
        try:
            answer = ask(route, body, readable, self.ledger, self.send, self.clock)
        except NoAnswer as error:
            self.requests += len(error.attempts)
            raise
        self.requests += len(answer.attempts)
        return answer.value


def readable(payload):
    """What reply() reads in the payload: a call or a text. Without any, the ledger writes the call down as a failure."""
    try:
        message = payload['choices'][0]['message']
        calls = [
            {'id': _storable(call['id']), 'function': {
                key: _storable(call['function'][key]) for key in ('name', 'arguments')
            }}
            for call in message.get('tool_calls') or ()
        ]
        text = _storable(message.get('content') or '')
    except (KeyError, IndexError, TypeError, AttributeError):
        raise ProviderError('bad_response', 'no message in the answer') from None
    if not calls and not text.strip():
        raise ProviderError('invalid_output', 'neither a text nor a call')
    spent = dict(zip(('prompt_tokens', 'completion_tokens'), usage(payload)))
    return {'choices': [{'message': {'content': text, 'tool_calls': calls}}], 'usage': spent}


def _storable(text):
    """
    Without what PostgreSQL refuses in a JSON: the character zero and half an emoji. The log
    keeps the calls as the model wrote them, and one of these would lose the whole turn.
    """
    return text.replace('\0', '').encode('utf-8', 'ignore').decode()


class ModelThenRules:
    """
    The model while it can and, from there to the end of the turn, the rules.

    They start again from what the person said, which is how they were measured: what the
    model was doing stays in the log, and in what the proposal is checked against. Except when
    it already had a proposal and only a second look was missing: then that one stands.
    """

    context_tokens = CONTEXT_TOKENS
    max_steps = MODEL_STEPS + RULES_STEPS

    def __init__(self, conversation, model, reason=''):
        self.conversation = conversation
        self.model = model
        self.reason = reason  # why the rules answer; empty while the model does
        self.rules = RulesModel()
        self.steps = 0
        self.asked_again = False
        self.since = None  # where the log was when the rules took the turn

    def reply(self, messages, tools):
        if not self.reason and self.steps == MODEL_STEPS:
            self.reason = 'step_limit'
        if not self.reason:
            self.steps += 1
            try:
                return self.model.reply(messages, tools)
            except ProviderError as error:
                # The loop asks again once after an HTTP error: a broken tool call comes back as a 400.
                if error.reason == 'http_error' and not self.asked_again:
                    self.asked_again = True
                    raise
                doubted = self._doubted()
                if doubted:
                    return doubted
                self.reason = error.reason
        return self._rules(tools)

    def _doubted(self):
        """
        The proposal that went back for a second look (tools.SecondLook), once more, as if the
        model had insisted. The look is one more call, and with the reviews already read the
        minute's quota does not always have it: what the model said stands over what the rules would.
        """
        log = self.conversation.messages
        if log[-1]['role'] != 'tool' or not json.loads(log[-1]['content']).get('error', '').startswith(LOOK_AGAIN):
            return None
        asked = next(message for message in reversed(log) if message.get('tool_calls'))
        call = next(call for call in asked['tool_calls'] if call['id'] == log[-1]['tool_call_id'])['function']
        return Reply(tool_calls=(ToolCall(f'again-{len(log)}', call['name'], call['arguments']),))

    def _rules(self, tools):
        log = self.conversation.messages
        if self.since is None:
            self.since = len(log)
        # Only what the person said, and when they saw options: the notes and the warnings of the
        # application also go as their turn.
        starts = set(self.conversation.starts)
        said = [message for position, message in enumerate(log[:self.since]) if position in starts or is_shown(message)]
        with span('rules', {names.REASON: self.reason}):
            reply = self.rules.reply([*said, *log[self.since:]], tools)
        # Their calls all have the same id, and a provider reads the whole conversation later.
        calls = tuple(replace(call, id=f'rules-{len(log)}-{number}') for number, call in enumerate(reply.tool_calls))
        return replace(reply, tool_calls=calls)
