"""
Does the trace of a turn explain why it went wrong?

It reads a turn back from its trace alone, without any text, and the evaluation looks for its
failures there again (runner.failures). They must be the same: one that is missing is something
nobody could find out later from a trace of the app.
"""
from ai_traces import attributes as names
from hiring_agent.loop import Step, Turn
from hiring_agent.tools import Option, Proposal, Worker


def turn_of(trace):
    """The turn as far as its trace (ai_traces.recorder.row) tells it."""
    root, *steps = [span['attributes'] for span in trace['spans']]
    return Turn(
        kind=root[names.OUTCOME],
        text='?' if root[names.ASKS] else '',
        proposal=_proposal(root) if names.TRADES in root else None,
        stop_reason=root.get(names.STOPPED, ''),
        steps=[
            Step(about[names.TOOL], {'zona': about.get(names.ZONE)}, about[names.TOOL_OUTCOME])
            for about in steps if names.TOOL in about
        ],
    )


def _proposal(root):
    options = zip(root[names.WORKERS], root[names.TRADES], root[names.MEETS])
    return Proposal(
        description='',
        options=tuple(Option(Worker(number, '', '', trade, True), '', meets=meets) for number, trade, meets in options),
        notice='aviso' if root[names.NOTICE] else '',
    )
