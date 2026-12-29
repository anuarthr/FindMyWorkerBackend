"""
What stands out in a trace: codes and data, in the order it happened. The web writes the sentences.

model_failed      a model that did not give a usable answer.
nobody_asked      no model could be asked, and the state each one was in.
waited            for the quota of the minute.
refused           what the code did not let the agent do.
second_look       a proposal sent back so that the model reads the reviews again.
nothing_found     a search without results.
rules             the rules answered, and why.
not_written       the help wrote no answer, and why: the person saw what the search found, if it was enough.
reasons_replaced  reasons the model gave and the data did not back.
left_out          something read in a chat that its messages do not prove, and the rule it breaks: nobody saw it.
lowered           agreements that only one of the two had written: they were shown as proposals.
stopped           the agent ended without an answer.
broke             an exception: its class and the step it came from.
"""
from .attributes import (
    ERROR, LEFT_OUT, LOWERED, OPERATION, OUTCOME, PASSAGES, REASON, REASONS_KEPT, REQUEST_MODEL, ROUTE, SOURCE,
    STATES, STOPPED, TOOL, TOOL_OUTCOME, WORKERS,
)


def findings(spans):
    root, *steps = spans
    asked = {step['parent'] for step in steps if step['attributes'].get(OPERATION) == 'chat'}
    found = [finding for step in steps for finding in _of_step(step, asked)]
    about = root['attributes']
    if about.get(SOURCE) == 'rules':
        found.append({'code': 'rules', 'reason': about.get(REASON, '')})
    elif False in about.get(REASONS_KEPT, ()):  # the rules give no reasons of their own
        found.append({'code': 'reasons_replaced', 'count': about[REASONS_KEPT].count(False)})
    found.extend({'code': 'left_out', 'reason': rule} for rule in about.get(LEFT_OUT, ()))
    if about.get(LOWERED):
        found.append({'code': 'lowered', 'count': about[LOWERED]})
    if about.get(OUTCOME) == 'unavailable':
        found.append({'code': 'not_written', 'reason': about.get(REASON, '')})
    if STOPPED in about:
        found.append({'code': 'stopped', 'reason': about[STOPPED]})
    if ERROR in about:
        # It went through every step that holds the one it came from, which started the last.
        crossed = [step['name'] for step in spans if step['attributes'].get(ERROR) == about[ERROR]]
        found.append({'code': 'broke', 'reason': about[ERROR], 'step': crossed[-1]})
    return found


def _of_step(step, asked):
    about = step['attributes']
    error, tool = about.get(ERROR), about.get(TOOL, step['name'])
    if step['name'] == 'wait_for_room':
        yield {'code': 'waited', 'ms': step['duration_ms']}
    elif about.get(OPERATION) == 'chat' and error:
        yield {'code': 'model_failed', 'model': about.get(REQUEST_MODEL, ''), 'reason': error}
    elif ROUTE in about and error and step['id'] not in asked:
        yield {'code': 'nobody_asked', 'reason': error, 'states': about.get(STATES, [])}
    elif about.get(TOOL_OUTCOME) == 'rejected':
        yield {'code': 'refused', 'tool': tool, 'reason': error or ''}
    elif about.get(TOOL_OUTCOME) == 'questioned':
        yield {'code': 'second_look', 'tool': tool}
    elif [] in (about.get(WORKERS), about.get(PASSAGES)):
        yield {'code': 'nothing_found', 'tool': tool}
