"""
What a turn of the agent leaves in its trace (ai_traces): who decided, which tools it used, what
the code refused and what the person ended up seeing. Codes, numbers and ids, never a text.

It has to be enough to know why a turn went wrong: eval/traced.py checks it with the scenarios.
"""
from ai_traces import attributes as names
from ai_traces.spans import root

from .prompts import AGENT_PROMPT_VERSION
from .tools import PROPOSE, SEARCH, TOOLS

TOOL_NAMES = {tool['function']['name'] for tool in TOOLS}


def turn_trace(conversation, conversation_id):
    """The trace of the next message of a conversation, still to be added to its log."""
    return root('agent', 'invoke_agent hiring_agent', {
        names.OPERATION: 'invoke_agent',
        names.AGENT: 'hiring_agent',
        names.CONVERSATION: str(conversation_id),
        names.PROMPT: 'hiring_agent',
        names.PROMPT_VERSION: AGENT_PROMPT_VERSION,
        names.TURN: len(conversation.starts) + 1,
    })


def ended(turn, conversation, source='', reason=''):
    """How the turn ended, for the root of its trace."""
    asked, proposal = conversation.asked, turn.proposal
    about = {
        names.SOURCE: source,
        names.REASON: reason,
        names.OUTCOME: turn.kind,
        names.ASKS: '?' in turn.text,
        names.STOPPED: turn.stop_reason,
        names.QUALITY: asked.quality.replace(' ', '_'),
        names.MINIMUM: asked.minimum,
        names.CLEARED: conversation.cleared,
        names.NOTED: conversation.noted,
    }
    if proposal:
        about.update({
            names.WORKERS: [option.worker.id for option in proposal.options],
            names.TRADES: [option.worker.profession for option in proposal.options],
            names.MEETS: [option.meets or 'not_asked' for option in proposal.options],
            names.REASONS_KEPT: [option.reason_kept for option in proposal.options],
            names.NOTICE: bool(proposal.notice),
        })
    return about


def called(call):
    """A tool the model asks for. An invented name could be anything, also something the person wrote."""
    tool = call.name if call.name in TOOL_NAMES else 'unknown'
    return f'execute_tool {tool}', {
        names.OPERATION: 'execute_tool', names.TOOL: tool, names.TOOL_TYPE: 'function',
    }


def used(step, result, known):
    """
    What came out of it, and what it was asked for that is not a text.

    Of the workers, only the `known` ones, who came out of a search: the model can take any other
    number from what the person wrote, such as the one of their identity card.
    """
    arguments = step.arguments
    workers = arguments.get('trabajador_ids')
    if step.tool == SEARCH and step.outcome != 'rejected':
        workers = [worker['trabajador_id'] for worker in result.get('trabajadores', ())]
    elif step.tool == PROPOSE:
        workers = [option['trabajador_id'] for option in arguments.get('opciones', ())]
    return {
        names.TOOL_OUTCOME: step.outcome,
        names.TRADE: arguments.get('oficio'),
        names.ZONE: arguments.get('zona'),
        names.MINIMUM: arguments.get('calificacion_minima'),
        names.WORKERS: workers and [worker for worker in workers if worker in known],
    }
