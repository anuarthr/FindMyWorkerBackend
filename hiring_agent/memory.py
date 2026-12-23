"""
What the model reads of a conversation that has grown.

A model remembers nothing: every call sends the whole conversation again, so each
turn costs more than the one before. The ceiling is not the context window of the
model (131,072 tokens) but the free quota: 8,000 tokens a minute, which the two or
three calls of a turn share.

So the log and the context are two things. The log has every message and is what
store.py keeps. The context is what one call sends. While the log fits in the budget,
they are the same. When it does not:

1. The old turns stay, without what the tools returned: the model can ask again. Of
   each proposal, what the person saw of it stays.
2. If that is not enough, the oldest turns become notes, one by one until it fits.

The turn before is not touched while there is room: «ese» or «el segundo» speak of it.

The code writes the notes, not a model. What matters of an old turn is what the person
said, which is short and goes as they wrote it, and which workers they saw, which the
code has as data. A summary by a model spends a request of the day's quota and can add
something that nobody said. docs/AGENT_MEMORY.md has the comparison.
"""
import json
from dataclasses import replace

from ai_gateway.tokens import estimate_prompt_tokens

from . import tools

# Tokens of a request, with its instructions and tools, that the old turns may not exceed.
# Three calls of this size, with what they answer, fill the 8,000 tokens of a minute.
CONTEXT_TOKENS = 2_500
STORY_MAX_CHARS = 2_500  # of the notes, without the data of the workers
WORKERS_MAX = 10
CLEARED = {'aviso': 'Resultado borrado por viejo. Si lo necesitas, repite la llamada.'}
SEEN = 'La persona vio estas opciones, en este orden. No se creó ninguna solicitud.'
# The notes go as the person's turn, like the application's warnings: some chat templates
# drop a system message in the middle. After the instructions, so that these and the
# tools stay the same from one call to the next and the provider can reuse them.
LABEL = '[Notas de la aplicación]'
ABOUT = (
    f'{LABEL} Lo que dijo la persona y lo que hiciste hasta ahora, en orden y sin cambiar ningún dato. '
    'Lo que pidió o descartó sigue valiendo.'
)
SAID = '- Dijo: '


def context(conversation, budget):
    """The messages of the next call. budget None: a reader without limits gets the whole log."""
    messages = conversation.messages
    if budget is None:
        return messages
    notes = [{'role': 'user', 'content': conversation.notes}] if conversation.notes else []
    old = without_results(conversation, max(1, conversation.noted), conversation.cleared)
    return [messages[0], *notes, *old, *messages[max(1, conversation.cleared):]]


def size(conversation, budget):
    """Tokens of the next call, estimated."""
    return estimate_prompt_tokens({'messages': context(conversation, budget), 'tools': tools.TOOLS})


def compact(conversation, budget):
    """
    Makes room when the next call would weigh more than budget.

    It runs when the person writes, never in the middle of a turn: there the model
    needs what it has just asked for.
    """
    if budget is None or size(conversation, budget) <= budget:
        return
    *old, _ = conversation.starts
    conversation.cleared = max(conversation.cleared, *old[-1:], 0)
    for start in conversation.starts[1:]:
        if size(conversation, budget) <= budget:
            return
        if start > conversation.noted:
            conversation.noted, conversation.notes = start, write_notes(conversation, start)
            conversation.cleared = max(conversation.cleared, start)


def without_results(conversation, start, end):
    """The messages from start to end, with what the tools returned taken out. What a proposal showed stays."""
    messages = conversation.messages[:end]
    for position, name, arguments in _calls(messages, start):
        result = CLEARED
        if name == tools.PROPOSE:
            # The figures of the data: the reason that the model gave may have been replaced (tools.build_proposal).
            result = {'ok': SEEN, 'opciones': [_worker_line(conversation, worker) for worker in _proposed(arguments)]}
        messages[position] = {**messages[position], 'content': json.dumps(result, ensure_ascii=False)}
    return messages[start:]


def write_notes(conversation, until):
    """The messages before `until`: what the person said and saw, in order, and the data of those workers."""
    lines, named = _story(conversation, until)
    shown = list(dict.fromkeys(reversed(named)))[:WORKERS_MAX]
    notes = [ABOUT, *_shorten(lines)]
    if shown:
        notes += ['Trabajadores de los que ya se habló:', *(_worker_line(conversation, worker) for worker in shown)]
    return '\n'.join(notes)


def _calls(messages, start):
    """
    (position of its result, name, arguments) of each call that ran. The results come after it, in its order (loop.py).

    A refused call is not here: its error stays in the log, or the call would seem good.
    """
    calls = []
    for position in range(start, len(messages)):
        for offset, call in enumerate(messages[position].get('tool_calls') or (), start=1):
            if 'error' in json.loads(messages[position + offset]['content']):
                continue
            try:
                arguments = tools.parse(call['function']['name'], call['function']['arguments'])
            except tools.ToolInputError:  # it ran in another version of the code (store.py)
                continue
            calls.append((position + offset, call['function']['name'], arguments))
    return calls


def _story(conversation, until):
    """A line for each thing that happened, and the ids of the workers in them, in order."""
    messages, starts = conversation.messages[:until], set(conversation.starts)
    calls = {position: call for position, *call in _calls(messages, 1)}
    lines, named = [], []
    for position, message in enumerate(messages):
        if position in starts:
            lines.append(f'{SAID}«{_quote(message["content"])}»')
        elif position in calls:
            line, ids = _call_line(*calls[position])
            lines += [line] if line else []
            named += ids
        elif message['role'] == 'assistant' and position + 1 in starts | {until} and '?' in message['content']:
            # «En el baño» says nothing without the question it answers. Only the last message
            # of a turn: the person does not see the others.
            lines.append(f'- Preguntaste: «{_quote(message["content"])}»')
    return lines, named


def _call_line(name, arguments):
    """What a call did, if it is worth telling, and the workers it was about."""
    if name == tools.PROPOSE:
        ids = _proposed(arguments)
        order = ', '.join(map(str, ids))
        return f'- Propusiste a {order}, en ese orden, para: «{_quote(arguments["descripcion"])}»', ids
    if name == tools.REVIEWS:
        worker_id = arguments['trabajador_id']
        return f'- Leíste las reseñas de {worker_id}.', [worker_id]
    # Of a search, only the conditions: the person gave them, and they are data here.
    conditions = [f'{key} {arguments[key]}' for key in ('zona', 'calificacion_minima') if arguments[key]]
    trade = arguments['oficio'] or 'trabajadores'
    return f'- Buscaste {trade} con {" y ".join(conditions)}.' if conditions else '', []


def _proposed(arguments):
    return [option['trabajador_id'] for option in arguments['opciones']]


def _worker_line(conversation, worker_id):
    worker = conversation.evidence.workers.get(worker_id)
    if worker is None:  # kept by another version of the code (store.py)
        return f'{worker_id}'
    # Without the distance: it was to the place of that search, and the person may have changed it.
    return f'{worker.id} {worker.name}, {worker.profession}. {tools.facts_line(replace(worker, distance_km=None))}'


def _shorten(lines):
    """
    When they do not fit, the oldest go first, and the person's after all the others: what
    they said cannot be searched again. The first line, which tells the job, always stays.
    """
    kept, left = dict(enumerate(lines)), STORY_MAX_CHARS - sum(map(len, lines))
    for said in (False, True):
        for number, line in list(kept.items())[1:]:
            if left < 0 and line.startswith(SAID) is said:
                left += len(kept.pop(number))
    first, *rest = kept.values()
    missing = len(lines) - len(kept)
    return [first, *([f'- (Aquí faltan {missing} pasos viejos, que no caben.)'] if missing else []), *rest]


def _quote(text):
    # A closing mark inside would let a message pass for a note of the application.
    return ' '.join(text.split()).replace('»', '"').replace('«', '"')
