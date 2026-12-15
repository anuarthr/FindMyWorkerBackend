"""
Runs the evaluation set through interpret(), the same function the endpoint
uses, with the rules, a live model or the recorded answers of a model.
"""
import json
import time
from datetime import date

from intake.prompts import PROMPT_VERSION
from intake.providers import ProviderError, load_recording, recording_path
from intake.service import interpret

from .dataset import load_descriptions

DEFAULT_RETRY_AFTER = 10  # seconds, when a 429 does not say


class PatientProvider:
    """
    A live provider for the evaluation: one call every `pause` seconds, waits
    out 429s instead of falling back to the rules, and keeps every answer so
    it can be recorded. It does not count against the web app's daily limit.

    run() calls wait_turn() before each description, outside interpret(), and
    takes `waited` (the 429 waits) out of the latency: neither is the model's.
    """

    counts_against_budget = False

    def __init__(self, inner, pause=2.5, max_retries=6, sleep=time.sleep, clock=time.monotonic):
        self.inner = inner
        self.name = inner.name
        self.model = inner.model
        self.pause = pause
        self.max_retries = max_retries
        self.sleep = sleep
        self.clock = clock
        self.last_call = None
        self.answers = {}  # message sent -> what to record
        self.retries = 0
        self.waited = 0.0  # seconds spent waiting out 429s since the last wait_turn()

    def complete(self, system, user):
        for attempt in range(self.max_retries + 1):
            try:
                completion = self.inner.complete(system, user)
            except ProviderError as error:
                if error.reason == 'rate_limited' and attempt < self.max_retries:
                    self.retries += 1
                    seconds = error.retry_after or DEFAULT_RETRY_AFTER
                    self.sleep(seconds)
                    self.waited += seconds
                    continue
                self.answers[user] = {'error': error.reason}
                raise
            self.answers[user] = {
                'data': completion.data,
                'prompt_tokens': completion.prompt_tokens,
                'completion_tokens': completion.completion_tokens,
            }
            return completion

    def wait_turn(self):
        self.waited = 0.0
        if self.last_call is not None:
            remaining = self.pause - (self.clock() - self.last_call)
            if remaining > 0:
                self.sleep(remaining)
        self.last_call = self.clock()


def run(items, provider, progress=None):
    """{description id: Interpretation}, without the result cache or the daily limit."""
    results = {}
    wait_turn = getattr(provider, 'wait_turn', None)
    for number, item in enumerate(items, 1):
        if wait_turn:
            wait_turn()
        result = interpret(item.text, provider=provider, use_cache=False, use_budget=False)
        waited = getattr(provider, 'waited', 0)
        if waited:
            result.latency_ms = round(max(result.latency_ms - waited * 1000, 0.0), 1)
        results[item.id] = result
        if progress:
            progress(number, len(items), item, results[item.id])
    return results


def save_recording(model, items, results, answers, run_settings):
    """
    Write what the model answered to intake/eval/recorded/<model>.json.

    Answers recorded before with the same model, prompt version and settings
    are kept (dev and test can be recorded in different runs); the ones of
    this run replace them. Anything else starts a new recording.
    """
    path = recording_path(model)
    kept = {}
    if path.exists():
        old = json.loads(path.read_text(encoding='utf-8'))
        if (old.get('model'), old.get('prompt_version'), old.get('settings')) == (model, PROMPT_VERSION, run_settings):
            kept = {entry['id']: entry for entry in old.get('items', [])}
    today = date.today().isoformat()
    for item in items:
        if results[item.id].source == 'guard':
            kept.pop(item.id, None)  # the filter answered: nothing was sent
            continue
        sent = results[item.id].sent
        if sent in answers:
            kept[item.id] = {'id': item.id, 'recorded_on': today, 'sent': sent, **answers[sent]}
    order = [item.id for item in load_descriptions()]
    recording = {
        'about': (
            'Respuestas de un modelo real al conjunto de evaluación (intake/eval), para '
            'repetirlas sin red: el proveedor simulado las sirve en la demo y en CI. '
            'sent es lo que recibió el modelo, ya sin datos personales.'
        ),
        'model': model,
        'prompt_version': PROMPT_VERSION,
        'settings': run_settings,
        'items': sorted(kept.values(), key=lambda entry: order.index(entry['id']) if entry['id'] in order else len(order)),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(recording, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    load_recording.cache_clear()
    return path
