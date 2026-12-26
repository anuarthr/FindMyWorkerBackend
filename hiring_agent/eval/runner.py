"""
Runs the scenarios (data/scenarios.json) with a model and scores its path, not
only where it ended.

complete    every turn ended as expected and with the expected workers.
extra       tool calls beyond the ones that were enough.
rejected    calls the code refused: invented workers, bad arguments.
questioned  proposals sent back so that the model reads the reviews again.
replaced    reasons with a number the worker does not have or a false comparison.
verdicts    of the workers whose reviews the scenario has an answer for, how many
            the proposal gets right, and how many it had right before it was sent
            back. A scenario can be complete with one wrong.
unexplained failures that the trace of the turn alone does not show, or shows and are not there (traced.py).
"""
import json
import time
from dataclasses import replace
from pathlib import Path

from ai_traces.spans import keep
from hiring_agent.loop import Conversation, run_turn
from hiring_agent.tools import PROPOSE, SEARCH
from hiring_agent.tracing import ended, turn_trace
from intake.providers import ProviderError

from .traced import turn_of
from .world import World

SCENARIOS_FILE = Path(__file__).resolve().parent / 'data' / 'scenarios.json'
COUNTS = (
    'calls', 'extra', 'rejected', 'questioned', 'replaced', 'verdicts', 'verdicts_right', 'verdicts_first',
    'model_calls', 'tokens', 'unexplained',
)


class RunStopped(Exception):
    """The provider cannot be asked now, and why. It says nothing of the agent."""


class PatientModel:
    """
    A real model for the evaluation: one call every `pause` seconds. It waits out
    the limit per minute. At the daily one, or with no connection, it raises
    RunStopped, which is not a ProviderError, so the scenario is left without a
    result and not with a failure.
    """

    max_retries = 6
    max_wait = 120  # seconds: a limit per minute does not ask for more

    def __init__(self, inner, pause=2.5, sleep=None):
        self.inner, self.pause, self.sleep = inner, pause, sleep or time.sleep
        self.context_tokens = getattr(inner, 'context_tokens', None)

    def reply(self, messages, tools):
        for attempt in range(self.max_retries + 1):
            self.sleep(self.pause)
            try:
                return self.inner.reply(messages, tools)
            except ProviderError as error:
                if error.reason == 'unreachable':
                    raise RunStopped('There is no connection with the provider') from None
                if error.reason != 'rate_limited':
                    raise
                wait = error.retry_after or 30
                if wait > self.max_wait or attempt == self.max_retries:
                    raise RunStopped(
                        f'The provider refuses more calls and asks to wait {wait:.0f} s: it looks like its daily limit'
                    ) from None
                self.sleep(wait)


def load_scenarios(split=None):
    scenarios = json.loads(SCENARIOS_FILE.read_text(encoding='utf-8'))['scenarios']
    return [scenario for scenario in scenarios if split in (None, scenario['split'])]


def failures(turn, expect):
    """Why a turn is not what the scenario expects; empty when it is."""
    if turn.kind != expect['outcome']:
        reason = f" ({', '.join(turn.provider_errors) or turn.stop_reason})" if turn.stop_reason else ''
        return [f"terminó en {turn.kind}{reason} y se esperaba {expect['outcome']}"]
    found = []
    if expect.get('asks') and '?' not in turn.text:
        found.append('no preguntó')
    used = {step.tool for step in turn.steps if step.outcome == 'ok'}
    missing = set(expect.get('tools', ())) - used
    if missing:
        found.append(f"no usó {', '.join(sorted(missing))}")
    if 'zone' in expect and not any(
        step.tool == SEARCH and step.arguments.get('zona') == expect['zone'] for step in turn.steps
    ):
        found.append(f"no buscó en {expect['zone']}")
    if expect.get('notice') and not (turn.proposal and turn.proposal.notice):
        found.append('no avisó de que nadie cumple')
    if turn.proposal:
        ids = [option.worker.id for option in turn.proposal.options]
        trades = {option.worker.profession for option in turn.proposal.options}
        if 'profession' in expect and trades != {expect['profession']}:
            found.append(f"propuso {', '.join(sorted(trades))} y se esperaba {expect['profession']}")
        if 'first' in expect and ids[0] not in expect['first']:
            found.append(f"puso primero a {ids[0]} y se esperaba {expect['first']}")
        if 'only' in expect and not set(ids) <= set(expect['only']):
            found.append(f"propuso {ids} y solo valía {expect['only']}")
        if set(ids) & set(expect.get('exclude', ())):
            found.append(f"propuso {ids}, con alguien que no valía")
    return found


def run_scenario(scenario, model, world):
    conversation = Conversation()
    result = {'id': scenario['id'], 'split': scenario['split'], 'failures': [], **dict.fromkeys(COUNTS, 0), 'turns': []}
    for script in scenario['turns']:
        with keep() as traces, turn_trace(conversation, scenario['id']) as trace:
            turn = run_turn(script['says'], model, world, conversation)
            trace.set_attributes(ended(turn, conversation))
        found = failures(turn, script['expect'])
        result['failures'] += found
        # The detail of a provider's error is a text that comes from outside: the trace has only the reason.
        plain = failures(replace(turn, provider_errors=[]), script['expect'])
        result['unexplained'] += len(set(plain) ^ set(failures(turn_of(traces[0]), script['expect'])))
        result['calls'] += len(turn.steps)
        result['extra'] += max(0, len(turn.steps) - script['expect']['max_calls'])
        result['rejected'] += sum(step.outcome == 'rejected' for step in turn.steps)
        result['questioned'] += sum(step.outcome == 'questioned' for step in turn.steps)
        result['model_calls'] += turn.model_calls
        result['tokens'] += turn.prompt_tokens + turn.completion_tokens
        if turn.proposal:
            written = {o['trabajador_id'] for o in turn.steps[-1].arguments['opciones'] if o['razon']}
            result['replaced'] += sum(
                not option.reason_kept and option.worker.id in written for option in turn.proposal.options
            )
            first = next(s for s in turn.steps if s.tool == PROPOSE and s.outcome in ('ok', 'questioned'))
            before = {o['trabajador_id']: o['cumple'] for o in first.arguments['opciones']}
            for option in turn.proposal.options:
                answer = script['expect'].get('meets', {}).get(str(option.worker.id))
                if answer:
                    result['verdicts'] += 1
                    result['verdicts_right'] += option.meets == answer
                    result['verdicts_first'] += before.get(option.worker.id) == answer
        result['turns'].append({
            'says': script['says'], 'kind': turn.kind, 'text': turn.text, 'stop_reason': turn.stop_reason,
            'provider_errors': turn.provider_errors,
            'steps': [
                {'tool': s.tool, 'arguments': s.arguments, 'outcome': s.outcome, 'detail': s.detail}
                for s in turn.steps
            ],
            'options': [
                [o.worker.id, o.reason, o.meets, o.review] for o in turn.proposal.options
            ] if turn.proposal else [],
            'notice': turn.proposal.notice if turn.proposal else '',
        })
    return result


def run(model, split=None, done=()):
    """The result of each scenario as it finishes, so it can be kept. done are the ids to skip."""
    world = World()
    for scenario in load_scenarios(split):
        if scenario['id'] not in done:
            yield run_scenario(scenario, model, world)


def totals(results):
    return {
        'scenarios': len(results),
        'complete': sum(not result['failures'] for result in results),
        # A run that is resumed may have results from before a count existed.
        **{key: sum(result.get(key, 0) for result in results) for key in COUNTS},
    }


def markdown(results, title):
    columns = ('Partición', 'Completos', 'Veredictos', 'Llamadas', 'De más', 'Rechazadas', 'Devueltas',
               'Razones cambiadas', 'Tokens')
    lines = [f'# {title}', '', f"| {' | '.join(columns)} |", '|---' * len(columns) + '|']
    for split in ('dev', 'test'):
        part = [result for result in results if result['split'] == split]
        if part:
            t = totals(part)
            verdicts = f"{t['verdicts_right']} de {t['verdicts']} (antes de revisar, {t['verdicts_first']})"
            lines.append(f"| {split} | {t['complete']} de {t['scenarios']} | {verdicts if t['verdicts'] else ''} | "
                         f"{t['calls']} | {t['extra']} | "
                         f"{t['rejected']} | {t['questioned']} | {t['replaced']} | {t['tokens']} |")
    failed = [result for result in results if result['failures']]
    lines += ['', f'Escenarios sin completar ({len(failed)}):', '']
    lines += [f"- `{result['id']}`: {'; '.join(result['failures'])}" for result in failed]
    # The ones of a resumed run from before this count were not compared.
    compared = [result for result in results if 'unexplained' in result]
    found = sum(len(result['failures']) for result in compared)
    lines += ['', f"Con la traza sola se ven los mismos {found} fallos, salvo {totals(compared)['unexplained']}."]
    return '\n'.join(lines) + '\n'
