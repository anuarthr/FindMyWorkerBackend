"""
Compares what the model can be sent of a long conversation (IA-14).

todo            the whole log.
ventana         only the last two turns: the one before and the current one.
sin_resultados  the whole log, without what the tools returned in the old turns.
resumen         a summary of the old turns written by a model (recorded/summaries.json).
notas           notes about the old turns written by the code.

The application goes from todo to sin_resultados and from there to notas, as the
conversation grows (hiring_agent/memory.py). Here each one is forced on the same
conversations, and the last two turns go word for word in all of them. They are in
data/long_conversations.json with what the agent does in each turn, so their logs are
always the same and no model is asked. Two things are measured without a model: the
tokens of the next call and which facts are still in it. With a model, whether it
answers the last message well.
"""
import copy
import json
import math
import re
from itertools import count
from pathlib import Path

from ai_gateway.tokens import estimate_prompt_tokens
from hiring_agent import memory, tools
from hiring_agent.asked import Asked
from hiring_agent.deciders import RulesModel
from hiring_agent.loop import Conversation, Reply, ToolCall, run_turn
from mcp_server.untrusted import fold

from .runner import failures
from .world import World

LONG_FILE = Path(__file__).resolve().parent / 'data' / 'long_conversations.json'
SUMMARIES_FILE = Path(__file__).resolve().parent / 'recorded' / 'summaries.json'
STRATEGIES = ('todo', 'ventana', 'sin_resultados', 'resumen', 'notas')
SUMMARY_LABEL = f'{memory.LABEL} Resumen de lo anterior:'


def load():
    conversations = json.loads(LONG_FILE.read_text(encoding='utf-8'))['conversations']
    for item in conversations:
        item['turns'][0]['first'] = True
    return conversations


def plain(text):
    """Text to look for things in: no accents or bold marks, and 40.000, 40,000 and 40 000 written alike."""
    text = re.sub(r'(?<=\d)[.,\s](?=\d{3}(?!\d))', '', fold(text).replace('*', ''))
    return re.sub(r'(?<=\d),(?=\d)', '.', text)


def load_summaries():
    return json.loads(SUMMARIES_FILE.read_text(encoding='utf-8')) if SUMMARIES_FILE.exists() else {}


class ScriptedAgent:
    """Does what the file says in one turn, and writes down what each call would weigh."""

    _ids = count(1)

    def __init__(self, script, conversation, context_tokens=None):
        self.context_tokens = context_tokens
        self.conversation = conversation
        self.steps = self._steps(script)
        self.sizes = []

    def reply(self, messages, tool_list):
        self.sizes.append(estimate_prompt_tokens({'messages': messages, 'tools': tool_list}))
        return next(self.steps)

    def _steps(self, script):
        if 'search' in script:
            yield self._calls((tools.SEARCH, script['search']))
        evidence, quality = self.conversation.evidence, self.conversation.asked.quality
        # Without the reviews of everybody it proposes, a quality that the person asked for has no answer.
        unread = [worker_id for worker_id in script.get('propose', ()) if worker_id not in evidence.reviews]
        reviews = [*script.get('reviews', ()), *(unread if quality else ())]
        if reviews:
            yield self._calls((tools.REVIEWS, {'trabajador_ids': reviews}))
        if 'propose' in script:
            yield self._calls((tools.PROPOSE, {
                'descripcion': script['description'],
                'opciones': [
                    {
                        'trabajador_id': worker_id,
                        # Their own figures: as long as the reasons a model writes, and accepted by the checks.
                        'razon': tools.facts_line(evidence.workers[worker_id]),
                        **RulesModel.verdict(tools.reviews_for_model(
                            evidence.workers[worker_id], evidence.reviews.get(worker_id, ()),
                        ), quality),
                    }
                    for worker_id in script['propose']
                ],
            }))
        if 'answers' in script:
            yield Reply(text=script['answers'])

    def _calls(self, *calls):
        return Reply(tool_calls=tuple(
            ToolCall(f'call-{next(self._ids)}', name, json.dumps(arguments, ensure_ascii=False))
            for name, arguments in calls
        ))


def replay(turns, world, conversation=None, context_tokens=None):
    """The conversation after those turns, and the weight of the calls of each one."""
    conversation = conversation or Conversation()
    sizes = []
    for script in turns:
        if script.get('first'):
            # Several of them in a row (growth) are of different people: what one asked for is not for the next.
            conversation.asked = Asked()
        agent = ScriptedAgent(script, conversation, context_tokens)
        turn = run_turn(script['says'], agent, world, conversation)
        expected = 'proposal' if 'propose' in script and 'answers' not in script else 'message'
        if turn.kind != expected or any(step.outcome == 'rejected' for step in turn.steps):
            raise ValueError(f"The script of «{script['says']}» does not run: {turn.steps}")
        sizes.append(agent.sizes)
    return conversation, sizes


def shorten(conversation, strategy, summary=''):
    """Leaves the old turns as the strategy says. The last one stays whole: the next message may be about it."""
    until = conversation.starts[-1]
    if strategy != 'todo':
        conversation.cleared = until
    if strategy in ('ventana', 'resumen', 'notas'):
        conversation.noted = until
        conversation.notes = {
            'ventana': '', 'resumen': f'{SUMMARY_LABEL} {summary}', 'notas': memory.write_notes(conversation, until),
        }[strategy]


def next_call(conversation, says, strategy='todo', summary='', budget=math.inf):
    """The messages that the model is sent when the person writes once more."""
    conversation = copy.deepcopy(conversation)
    shorten(conversation, strategy, summary)
    conversation.starts.append(len(conversation.messages))
    conversation.messages.append({'role': 'user', 'content': says})
    memory.compact(conversation, budget)
    return memory.context(conversation, budget)


def weigh(messages):
    return estimate_prompt_tokens({'messages': messages, 'tools': tools.TOOLS})


def forgotten(facts, messages):
    """The facts of the conversation that are not in what the model reads. The instructions do not count."""
    text = plain(' '.join(json.dumps(message, ensure_ascii=False) for message in messages[1:]))
    return [fact['what'] for fact in facts if not any(words in text for words in fact['any'])]


def compare(strategies=STRATEGIES):
    """strategy -> one row for each conversation: tokens of the next call and facts that are missing."""
    world, summaries, rows = World(), load_summaries().get('summaries', {}), {name: [] for name in strategies}
    for item in load():
        conversation, _ = replay(item['turns'], world)
        for name in strategies:
            sent = next_call(conversation, item['last']['says'], name, summaries.get(item['id'], ''))
            rows[name].append({
                'id': item['id'], 'tokens': weigh(sent), 'facts': len(item['facts']),
                'forgotten': forgotten(item['facts'], sent),
            })
    return rows


def growth():
    """
    The conversations of the file one after another, as a single one: what the next call weighs
    and how many of its facts it still has, for the whole log and for what the application sends.
    """
    world, conversation, facts, rows = World(), Conversation(), [], []
    for item in load():
        replay(item['turns'], world, conversation)
        facts += item['facts']
        sent = {
            'todo': next_call(conversation, 'Gracias'),
            'sin_resultados': next_call(conversation, 'Gracias', 'sin_resultados'),
            'app': next_call(conversation, 'Gracias', budget=memory.CONTEXT_TOKENS),
        }
        rows.append({
            'turns': len(conversation.starts), 'facts': len(facts),
            'tokens': {name: weigh(messages) for name, messages in sent.items()},
            'kept': {name: len(facts) - len(forgotten(facts, messages)) for name, messages in sent.items()},
        })
    return rows


def final_failures(turn, expect):
    """runner.failures and what only these conversations look at: what is said and what the request describes."""
    found = failures(turn, expect)
    if not found:
        written = plain(turn.proposal.description if turn.proposal else turn.text)
        for alternatives in expect.get('describes', []) + expect.get('says', []):
            if not any(words in written for words in alternatives):
                found.append(f'no dice «{alternatives[0]}»')
    return found


class Reader:
    """A model that is sent the conversation as the strategy left it, and writes down what each call weighs."""

    context_tokens = math.inf

    def __init__(self, inner):
        self.inner, self.estimated = inner, []

    def reply(self, messages, tool_list):
        self.estimated.append(weigh(messages))
        return self.inner.reply(messages, tool_list)


def run_last(item, strategy, model, world, summary=''):
    """The last message of a conversation, answered by a model that reads it as the strategy leaves it."""
    conversation, _ = replay(item['turns'], world)
    shorten(conversation, strategy, summary)
    before, reader = len(conversation.messages), Reader(model)
    turn = run_turn(item['last']['says'], reader, world, conversation)
    return {
        'id': item['id'], 'strategy': strategy, 'failures': final_failures(turn, item['last']['expect']),
        'kind': turn.kind, 'text': turn.text, 'provider_errors': turn.provider_errors, 'stop_reason': turn.stop_reason,
        'model_calls': turn.model_calls, 'estimated': reader.estimated,
        'prompt_tokens': turn.prompt_tokens, 'completion_tokens': turn.completion_tokens,
        'steps': [[step.tool, step.arguments, step.outcome, step.detail] for step in turn.steps],
        'description': turn.proposal.description if turn.proposal else '',
        'options': [option.worker.id for option in turn.proposal.options] if turn.proposal else [],
        'log': conversation.messages[before:],
    }


# It asks for everything the facts of the file look at, so that the comparison is fair.
SUMMARY_PROMPT = (
    'Resume esta conversación entre una persona y el asistente de FindMyWorker, para que otro asistente la siga '
    'sin haberla leído. Cuenta qué necesita la persona y cada detalle que dio, sus condiciones (zona, presupuesto, '
    'horarios, calificación), qué trabajadores se le propusieron, con su número, su nombre, su tarifa y su '
    'calificación, y a quiénes eligió o descartó. No inventes nada. Como mucho 150 palabras, en español.'
)


def summarize(item, live, world):
    """The old turns of a conversation summarized by a model: the same ones that the notes stand for."""
    conversation, _ = replay(item['turns'], world)
    # With the last message, the turn before it is the last one that goes word for word.
    old = conversation.messages[1:conversation.starts[-1]]
    payload = live.post({
        'model': live.model,
        'messages': [
            {'role': 'system', 'content': SUMMARY_PROMPT},
            {'role': 'user', 'content': '\n'.join(json.dumps(message, ensure_ascii=False) for message in old)},
        ],
        'temperature': live.temperature,
        'max_completion_tokens': live.max_completion_tokens,
        **({'reasoning_effort': live.reasoning_effort} if live.reasoning_effort else {}),
    })
    return ' '.join((payload['choices'][0]['message'].get('content') or '').split())


def context_report(rows, day, grown=()):
    lines = [f'# Memoria del agente (IA-14), {day.isoformat()}', '',
             '| Estrategia | Datos que siguen | Tokens de la llamada, media | Máximo |', '|---|---|---|---|']
    for name, items in rows.items():
        facts, lost = sum(row['facts'] for row in items), sum(len(row['forgotten']) for row in items)
        sizes = [row['tokens'] for row in items]
        lines.append(f'| {name} | {facts - lost} de {facts} | {sum(sizes) / len(sizes):.0f} | {max(sizes)} |')
    for name, items in rows.items():
        lost = [f"- `{row['id']}`: {'; '.join(row['forgotten'])}" for row in items if row['forgotten']]
        lines += ['', f'Lo que falta con {name}:', '', *lost] if lost else []
    if grown:
        names = list(grown[0]['tokens'])
        lines += ['', f'Una sola conversación que crece; app es lo que manda la aplicación (tope de '
                  f'{memory.CONTEXT_TOKENS}). Tokens de la llamada y datos que siguen:', '',
                  f"| Turnos | {' | '.join(names)} |", '|---' * (len(names) + 1) + '|']
        for row in grown:
            cells = [f"{row['tokens'][name]} ({row['kept'][name]} de {row['facts']})" for name in names]
            lines.append(f"| {row['turns']} | {' | '.join(cells)} |")
    return '\n'.join(lines) + '\n'


def answers_report(done, model, day):
    lines = [f'# Último mensaje de cada conversación, {model}, {day.isoformat()}', '',
             '| Estrategia | Bien | Llamadas | Tokens de entrada por llamada |', '|---|---|---|---|']
    for name in STRATEGIES:
        part = [row for row in done if row['strategy'] == name]
        if part:
            calls = sum(row['model_calls'] for row in part)
            tokens = sum(row['prompt_tokens'] for row in part) / max(1, calls)
            good = sum(not row['failures'] for row in part)
            lines.append(f'| {name} | {good} de {len(part)} | {calls} | {tokens:.0f} |')
    failed = [row for row in done if row['failures']]
    lines += ['', *(f"- `{row['id']}` {row['strategy']}: {'; '.join(row['failures'])}" for row in failed)]
    return '\n'.join(lines) + '\n'
