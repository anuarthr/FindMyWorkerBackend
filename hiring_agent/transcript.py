"""
What the person saw of a conversation, out of its log.

The log is what the model reads: calls, results, refusals and warnings of the application
that nobody saw. For the person there are only their messages and how each turn ended.
"""
from dataclasses import dataclass

from . import tools
from .asked import Asked
from .memory import notice_of, past_calls


@dataclass(frozen=True)
class Entry:
    role: str  # 'client' or 'agent'
    text: str = ''
    proposal: tools.Proposal | None = None

    @property
    def kind(self):
        return 'proposal' if self.proposal else 'message'


def transcript(conversation):
    """The entries, in order. The workers of a proposal are the ones of the evidence: bring it up to date before."""
    messages, starts = conversation.messages, conversation.starts
    entries, asked = [], Asked()
    for start, end in zip(starts, [*starts[1:], len(messages)]):
        entries.append(Entry('client', messages[start]['content']))
        entries += _ending(conversation, start + 1, end, asked.listen(messages[start]['content']).quality)
    return entries


def _ending(conversation, start, end, quality):
    """How the turn ended: the proposal that passed its checks or, without one, the last text."""
    messages = conversation.messages[:end]
    for position, name, arguments in past_calls(messages, start):
        if name == tools.PROPOSE:
            return [Entry('agent', proposal=_proposal(conversation, arguments, notice_of(messages[position]), quality))]
    # Next to a call, a text is not for the person. And the ones that were sent back have another after them.
    texts = [message['content'] for message in messages[start:] if message['role'] == 'assistant' and 'tool_calls' not in message]
    return [Entry('agent', texts[-1])] if texts else []


def _proposal(conversation, arguments, notice, quality):
    """
    With the data of today: a reason that gives the rate of that day becomes the facts, as in
    tools.build_proposal. Who closed their account is no longer an option.
    """
    evidence, chosen, verdicts = conversation.evidence, [], {}
    for option in arguments['opciones']:
        worker = evidence.workers.get(option['trabajador_id'])
        if worker is None:
            continue
        chosen.append((worker, option))
        if quality and option['cumple']:
            shows = option['cumple'] != 'sin_datos'
            review = tools.quoted_review(option['prueba'], evidence.reviews.get(worker.id, ())) if shows else ''
            verdicts[worker.id] = (option['cumple'], review)
    options = tools.options_shown(chosen, evidence, verdicts)
    return tools.Proposal(arguments['descripcion'], options, notice, quality)
