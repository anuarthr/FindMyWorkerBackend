"""A provider that answers from a script, for the tests: no network."""
from intake.providers import Completion

ANSWER = {
    'in_scope': True,
    'profession': 'PLUMBER',
    'urgency': 'SOON',
    'summary': 'El lavaplatos está tapado y el agua no baja.',
    'search_query': 'plomero destapar lavaplatos',
    'questions': ['¿Desde cuándo está tapado?'],
}


class FakeProvider:
    """Answers each call with the next outcome (an answer or a ProviderError); the last one repeats."""

    name = 'fake'
    model = 'fake-model'
    counts_against_budget = True

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes) or [ANSWER]
        self.calls = []

    def complete(self, system, user):
        self.calls.append((system, user))
        outcome = self.outcomes[min(len(self.calls), len(self.outcomes)) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return Completion(data=dict(outcome), model=self.model, prompt_tokens=900, completion_tokens=100)
