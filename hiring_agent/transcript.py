"""
What the person saw of a conversation, out of its log.

The log is what the model reads: calls, results, refusals and warnings of the application
that nobody saw. For the person there are only their messages and how each turn ended.
"""
from dataclasses import dataclass

from . import tools
from .memory import past_calls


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
    entries = []
    for start, end in zip(starts, [*starts[1:], len(messages)]):
        entries.append(Entry('client', messages[start]['content']))
        entries += _ending(conversation, start + 1, end)
    return entries


def _ending(conversation, start, end):
    """How the turn ended: the proposal that passed its checks or, without one, the last text."""
    messages = conversation.messages[:end]
    for _, name, arguments in past_calls(messages, start):
        if name == tools.PROPOSE:
            return [Entry('agent', proposal=_proposal(conversation, arguments))]
    # Next to a call, a text is not for the person. And the ones that were sent back have another after them.
    texts = [message['content'] for message in messages[start:] if message['role'] == 'assistant' and 'tool_calls' not in message]
    return [Entry('agent', texts[-1])] if texts else []


def _proposal(conversation, arguments):
    """
    With the data of today: a reason that gives the rate of that day becomes the facts, as in
    tools.build_proposal. Who closed their account is no longer an option.
    """
    evidence, options = conversation.evidence, []
    for option in arguments['opciones']:
        worker, reason = evidence.workers.get(option['trabajador_id']), option['razon']
        if worker is None:
            continue
        kept = bool(reason) and tools.is_grounded(reason, worker, evidence.reviews.get(worker.id))
        options.append(tools.Option(worker, reason if kept else tools.facts_line(worker), kept))
    return tools.Proposal(arguments['descripcion'], tuple(options))
