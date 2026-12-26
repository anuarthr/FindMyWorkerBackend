"""
The agent's loop: the model asks for a tool, the code decides whether it runs.

run_turn() takes what the person wrote and goes back and forth with the model
until one of three things happens:

message   the model answers with text: a question, or that it found nobody.
proposal  the model proposes workers and the proposal passes its checks
          (tools.build_proposal). The turn ends; nothing has been created.
stopped   the provider failed or the step limit was reached. stop_reason says
          which, and the caller decides what to show.

The person's text goes through the same filters as «Cuéntame qué pasa»: the
sentences that give orders to an assistant are removed (intake/guardrails.py)
and personal data is masked (intake/privacy.py) before the model reads it.

A model is any object with reply(messages, tools) -> Reply that raises
ProviderError. If it has context_tokens, the old turns of a long conversation
reach it shortened (memory.py); without it, it reads the whole log. If it has
max_steps, those are its calls in one turn, and not MAX_STEPS. A toolbox is any
object with search(...) -> list of Worker and reviews(worker_id) -> list of
Review.
"""
import json
import time
from dataclasses import dataclass, field

from ai_traces import attributes as names
from ai_traces.spans import fail, span
from intake.guardrails import strip_instructions
from intake.privacy import redact
from intake.providers import ProviderError
from mcp_server.untrusted import clean, fold

from . import memory, tools, tracing
from .asked import Asked
from .plain import plain
from .prompts import SYSTEM_PROMPT

# Calls to the model in one turn. The longest path without a mistake is four:
# search, reviews, the proposal and the same one after a second look.
MAX_STEPS = 6
# Calls that run from one single answer; the rest are refused.
MAX_CALLS_PER_REPLY = 3
MESSAGE_MAX_CHARS = 600
# What the model reads when it writes the workers in a message. It goes as the
# person's turn because some chat templates drop a system message in the middle.
USE_THE_TOOL = (
    '[Aviso de la aplicación] La persona no vio ese mensaje: nombra trabajadores que no has propuesto. '
    f'Si ya tienes las opciones, usa {tools.PROPOSE}.'
)
ONLY_ORDERS = 'Cuéntame qué necesitas arreglar o hacer en tu casa y te busco quién lo haga.'


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: object  # JSON text, as the provider sends it, or a dict


@dataclass(frozen=True)
class Reply:
    text: str = ''
    tool_calls: tuple = ()
    model: str = ''
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass(frozen=True)
class Step:
    """One tool call, for the trace: what was asked and what the code did with it."""

    tool: str
    arguments: dict
    outcome: str  # 'ok', 'repeated', 'rejected' (ToolInputError) or 'questioned' (SecondLook)
    detail: str = ''


@dataclass
class Conversation:
    # The whole log. What each call sends of it is memory.context().
    messages: list = field(default_factory=lambda: [{'role': 'system', 'content': SYSTEM_PROMPT}])
    starts: list = field(default_factory=list)  # where each message of the person is in the log
    cleared: int = 0  # up to here, the log goes without the results of the tools
    noted: int = 0  # and up to here, as notes
    notes: str = ''
    evidence: tools.Evidence = field(default_factory=tools.Evidence)
    asked: Asked = field(default_factory=Asked)
    answers: dict = field(default_factory=dict)  # reads already done: key -> result
    proposed: set = field(default_factory=set)  # ids the person has already seen


@dataclass
class Turn:
    kind: str = 'stopped'
    text: str = ''
    proposal: tools.Proposal | None = None
    stop_reason: str = ''
    steps: list = field(default_factory=list)
    model_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0.0
    provider_errors: list = field(default_factory=list)  # with their detail, such as 'http_error: 400'


def run_turn(text, model, toolbox, conversation=None):
    """One message of the person, and what the agent did with it. Extends conversation."""
    conversation = conversation or Conversation()
    turn = Turn()
    start = time.monotonic()
    kept, _ = strip_instructions(text)
    said = ' '.join(redact(kept)[0].split())
    if said:
        conversation.starts.append(len(conversation.messages))
        conversation.messages.append({'role': 'user', 'content': said})
        conversation.asked.listen(said)
        _converse(turn, model, toolbox, conversation)
    else:
        # Only orders to the assistant: nobody is asked, as in intake's «guard».
        turn.kind, turn.text = 'message', ONLY_ORDERS
    turn.latency_ms = round((time.monotonic() - start) * 1000, 1)
    return turn


def _converse(turn, model, toolbox, conversation):
    messages = conversation.messages
    budget = getattr(model, 'context_tokens', None)
    limit = getattr(model, 'max_steps', MAX_STEPS)
    memory.compact(conversation, budget)
    while turn.model_calls < limit:
        turn.model_calls += 1
        try:
            reply = model.reply(memory.context(conversation, budget), tools.TOOLS)
        except ProviderError as error:
            turn.provider_errors.append(str(error))
            # Groq's docs say a broken tool call comes back as a 400, so it is
            # worth asking again. Once per turn: a second error ends it.
            if error.reason == 'http_error' and len(turn.provider_errors) == 1:
                continue
            turn.stop_reason = error.reason
            return
        turn.prompt_tokens += reply.prompt_tokens
        turn.completion_tokens += reply.completion_tokens
        if not reply.tool_calls:
            text = plain(redact(reply.text or '')[0], conversation.evidence.workers)
            text = clean(text, MESSAGE_MAX_CHARS, single_line=False)
            if not text:
                turn.stop_reason = 'empty_answer'
                return
            messages.append({'role': 'assistant', 'content': text})
            if _names_unproposed(text, conversation):
                messages.append({'role': 'user', 'content': USE_THE_TOOL})
                turn.steps.append(Step('mensaje', {}, 'rejected', 'nombra trabajadores sin proponerlos'))
                with span('check_message', {names.TOOL_OUTCOME: 'rejected'}) as step:
                    fail(step, 'names_unproposed_workers')
                continue
            turn.kind, turn.text = 'message', text
            return
        messages.append(_assistant_message(reply))
        for position, call in enumerate(reply.tool_calls):
            # Every call gets an answer, also after a proposal: a provider refuses
            # a history with a call left open when the person writes again.
            if turn.proposal:
                result = {'error': 'Tu turno terminó con la propuesta.'}
            else:
                name, about = tracing.called(call)
                with span(name, about) as step:
                    result, refused = _run(turn, call, position, toolbox, conversation)
                    step.set_attributes(tracing.used(turn.steps[-1], result, conversation.evidence.workers))
                    if refused:
                        fail(step, refused)
            messages.append({
                'role': 'tool', 'tool_call_id': call.id, 'content': json.dumps(result, ensure_ascii=False),
            })
        if turn.proposal:
            turn.kind = 'proposal'
            return
    turn.stop_reason = 'step_limit'


def _names_unproposed(text, conversation):
    """
    A list of workers in a message skips every check of a proposal, and the
    person cannot choose from it. Once proposed, the model may talk about them.
    """
    written = fold(text)
    return any(
        worker_id not in conversation.proposed and fold(worker.name).rstrip('.') in written
        for worker_id, worker in conversation.evidence.workers.items()
    )


def _run(turn, call, position, toolbox, conversation):
    """The result of a call, as the model will read it, and why the code refused it, if it did."""
    arguments = {}
    evidence = conversation.evidence
    try:
        if position >= MAX_CALLS_PER_REPLY:
            raise tools.ToolInputError(f'Como mucho {MAX_CALLS_PER_REPLY} llamadas a la vez.', 'too_many_calls')
        arguments = tools.parse(call.name, call.arguments)
        if call.name == tools.PROPOSE:
            turn.proposal = tools.build_proposal(
                arguments, evidence, conversation.asked, second_look=turn.model_calls < MAX_STEPS,
            )
            shown = [option.worker.id for option in turn.proposal.options]
            conversation.proposed.update(shown)
            turn.steps.append(Step(call.name, arguments, 'ok'))
            return {
                'ok': 'La persona ya ve las opciones. No se ha creado ninguna solicitud.',
                'orden': shown,  # the code may have moved or left out some
                'aviso': turn.proposal.notice,
            }, ''
        key = json.dumps([call.name, arguments], sort_keys=True)
        if key in conversation.answers:
            turn.steps.append(Step(call.name, arguments, 'repeated'))
            return {'aviso': 'Ya hiciste esta misma llamada; este es su resultado.', **conversation.answers[key]}, ''
        if call.name == tools.SEARCH:
            workers = toolbox.search(**arguments)
            evidence.workers.update({worker.id: worker for worker in workers})
            evidence.last_found = [worker.id for worker in workers] or evidence.last_found
            result = tools.workers_for_model(workers, conversation.asked.quality)
        else:
            workers = [tools.known_worker(worker_id, evidence) for worker_id in arguments['trabajador_ids']]
            evidence.reviews.update({worker.id: toolbox.reviews(worker.id) for worker in workers})
            result = {
                'trabajadores': [tools.reviews_for_model(worker, evidence.reviews[worker.id]) for worker in workers],
            }
    except tools.ToolInputError as error:
        outcome = 'questioned' if isinstance(error, tools.SecondLook) else 'rejected'
        turn.steps.append(Step(clean(call.name, 40), arguments, outcome, str(error)))
        return {'error': str(error)}, error.code
    conversation.answers[key] = result
    turn.steps.append(Step(call.name, arguments, 'ok'))
    return result, ''


def _assistant_message(reply):
    return {
        'role': 'assistant',
        'content': reply.text or None,
        'tool_calls': [
            {
                'id': call.id,
                'type': 'function',
                'function': {
                    'name': call.name,
                    'arguments': call.arguments if isinstance(call.arguments, str)
                    else json.dumps(call.arguments, ensure_ascii=False),
                },
            }
            for call in reply.tool_calls
        ],
    }
