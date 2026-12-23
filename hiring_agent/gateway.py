"""
Who decides in the app: the model of the agent's route and, when it cannot, the rules.

deciders.py has one model alone, which is what the evaluation measures. Here each call
goes through the gateway (ai_gateway: the quota, the pauses, the ledger), and a turn always
ends with an answer and on time: a model without a key, without quota or too slow leaves
the turn to RulesModel, as in «Cuéntame qué pasa».
"""
from dataclasses import replace
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from ai_gateway.client import ProviderError
from ai_gateway.gateway import MIN_ATTEMPT_SECONDS, NoAnswer, ask
from ai_gateway.routes import get_route

from .deciders import RulesModel, ToolCallingModel
from .loop import MAX_STEPS
from .memory import CONTEXT_TOKENS

# For all the calls of a turn. The web waits 60 seconds and store.LEASE lasts 90: the rest
# is for the searches between calls and for the rules, if they have to finish.
MODEL_SECONDS = 40
# The rules need two steps, search and propose. The longest scenario of the evaluation, four.
MODEL_STEPS = MAX_STEPS - 2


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

    def __init__(self, route, seconds=MODEL_SECONDS, ledger=None, send=None, clock=timezone.now):
        self.route = route
        self.gateway = {'ledger': ledger, 'send': send, 'clock': clock}
        self.clock = clock
        self.ends = clock() + timedelta(seconds=seconds)
        self.requests = 0  # the ones that reached a model, with or without an answer

    def post(self, body):
        left = (self.ends - self.clock()).total_seconds()
        if left < MIN_ATTEMPT_SECONDS:
            raise ProviderError('timeout', 'the turn has no time left for the model')
        body = {key: value for key, value in body.items() if key != 'model'}
        try:
            answer = ask(
                replace(self.route, deadline=min(self.route.deadline, left)), body, says_something, **self.gateway,
            )
        except NoAnswer as error:
            self.requests += len(error.attempts)
            raise
        self.requests += len(answer.attempts)
        return answer.value


def says_something(payload):
    """The payload, if reply() can read a call or a text in it. If not, the ledger writes the call down as a failure."""
    try:
        message = payload['choices'][0]['message']
        for call in message.get('tool_calls') or ():
            call['id'], call['function']['name'], call['function']['arguments']
        empty = not message.get('tool_calls') and not (message.get('content') or '').strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        raise ProviderError('bad_response', 'no message in the answer') from None
    if empty:
        raise ProviderError('invalid_output', 'neither a text nor a call')
    return payload


class ModelThenRules:
    """
    The model while it can and, from there to the end of the turn, the rules.

    They start again from what the person said, which is how they were measured: what the
    model was doing stays in the log, and in what the proposal is checked against.
    """

    context_tokens = CONTEXT_TOKENS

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
                self.reason = error.reason
        return self._rules(tools)

    def _rules(self, tools):
        log = self.conversation.messages
        if self.since is None:
            self.since = len(log)
        # Only what the person said: the notes and the warnings of the application also go as their turn.
        said = [log[position] for position in self.conversation.starts]
        reply = self.rules.reply([*said, *log[self.since:]], tools)
        # Their calls all have the same id, and a provider reads the whole conversation later.
        calls = tuple(replace(call, id=f'rules-{len(log)}-{number}') for number, call in enumerate(reply.tool_calls))
        return replace(reply, tool_calls=calls)
