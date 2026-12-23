"""
A day of requests against the free quotas, to compare the strategies without
spending quota or touching production.

The routing is the real one (gateway.ask), with the ledger in memory. What is
simulated is the clock, the hours at which people ask and the providers: each
model has Groq's quotas, answers with the latency measured in the evaluation
and can be down for a while.

It is not a forecast, because the traffic is made up. It answers one question:
with the same requests, how many does each strategy leave to the rules, and
how long does it make people wait?
"""
import logging
import math
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from core.metrics import percentile

from .client import ProviderError, Reply
from .gateway import NoAnswer, ask
from .ledger import MemoryLedger
from .routes import Route
from .strategies import STRATEGIES
from .tokens import CHARS_PER_TOKEN, reserved_tokens

HOUR = 3600
MIDNIGHT = datetime(2026, 12, 23, 5, tzinfo=timezone.utc)  # in Colombia; any day will do

# What Groq gives each model for free (catalog.py), as buckets that refill little by little.
QUOTAS = {'requests': ((10, 60), (100, 24 * HOUR)), 'tokens': ((8_000, 60), (200_000, 24 * HOUR))}
# Milliseconds, mean and 95th percentile, of each model in the intake evaluation (docs/AI_GATEWAY.md).
LATENCY_MS = {
    'groq:gpt-oss-20b': (761, 1_360),
    'groq:gpt-oss-120b': (506, 713),
}
# Tokens of an average description in that evaluation.
PROMPT_TOKENS, COMPLETION_TOKENS = 1_270, 160
BODY = {
    # As long as a real one, so that the gateway sets aside the same.
    'messages': [{'role': 'user', 'content': 'x' * int(PROMPT_TOKENS * CHARS_PER_TOKEN)}],
    'max_completion_tokens': 1_024,
}


@dataclass(frozen=True)
class Scenario:
    name: str
    title: str
    requests: int
    first_hour: float
    last_hour: float
    outage: tuple[float, float] | None = None  # hours in which the main model does not answer


SCENARIOS = (
    Scenario('quiet', '60 peticiones entre las 7:00 y las 21:00', 60, 7, 21),
    Scenario('busy', '240 peticiones entre las 7:00 y las 21:00', 240, 7, 21),
    Scenario('burst', '40 peticiones en 10 minutos', 40, 10, 10 + 10 / 60),
    Scenario('outage', '120 peticiones, y el primer modelo caído de 10:00 a 13:00', 120, 7, 21, outage=(10, 13)),
)
# Policy -> title. The first is what the app did before the gateway: one model and, behind it, the rules.
NO_FALLBACK = 'no_fallback'
POLICIES = (NO_FALLBACK, *STRATEGIES)


class Clock:
    def __init__(self):
        self.now = MIDNIGHT

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


class Bucket:
    """A quota that refills little by little, not all at once at midnight."""

    def __init__(self, capacity, seconds):
        self.capacity, self.rate = capacity, capacity / seconds
        self.level, self.at = capacity, MIDNIGHT

    def seconds_until(self, amount, now):
        self.level = min(self.capacity, self.level + self.rate * (now - self.at).total_seconds())
        self.at = now
        return max(0.0, (amount - self.level) / self.rate)


def answer_seconds(deployment_id, rng):
    """How long an answer takes: log-normal, with the mean and the 95th percentile that were measured."""
    mean, slow = LATENCY_MS[deployment_id]
    z = 1.645  # standard deviations up to the 95th percentile
    spread = z - math.sqrt(z * z - 2 * math.log(slow / mean))
    return mean / 1000 * math.exp(rng.gauss(0, spread) - spread * spread / 2)


class SimulatedProviders:
    """Stands where the HTTP call goes: spends the quota, takes its time and answers, or fails."""

    def __init__(self, clock, rng, down=None, outage=None):
        self.clock, self.rng = clock, rng
        self.down, self.outage = down, outage
        self.buckets = {}

    def __call__(self, deployment, body, timeout):
        hour = (self.clock() - MIDNIGHT).total_seconds() / HOUR
        if deployment.id == self.down and self.outage and self.outage[0] <= hour < self.outage[1]:
            self.clock.advance(timeout)
            raise ProviderError('timeout')
        # What each quota needs to let the request in and what it takes in the end: the
        # tokens set aside and not used come back (tokens.py).
        buckets = self.buckets.setdefault(deployment.id, [
            (Bucket(*quota), *((1, 1) if kind == 'requests' else (reserved_tokens(body), PROMPT_TOKENS + COMPLETION_TOKENS)))
            for kind, quotas in QUOTAS.items() for quota in quotas
        ])
        wait = max(bucket.seconds_until(needed, self.clock()) for bucket, needed, _ in buckets)
        if wait > 0:
            self.clock.advance(0.1)
            raise ProviderError('rate_limited', retry_after=math.ceil(wait), status=429)
        for bucket, _, spent in buckets:
            bucket.level -= spent
        self.clock.advance(min(answer_seconds(deployment.id, self.rng), timeout))
        return Reply({'usage': {'prompt_tokens': PROMPT_TOKENS, 'completion_tokens': COMPLETION_TOKENS}})


def build_route(policy, deployments):
    if policy == NO_FALLBACK:
        return Route(name='simulated', deployments=deployments[:1])
    return Route(name='simulated', deployments=deployments, strategy=policy)


def run_day(scenario, policy, seed, deployments):
    """One day: what happened to each request. The same seed gives every policy the same arrivals."""
    rng = random.Random(f'{scenario.name}-{seed}')
    arrivals = sorted(rng.uniform(scenario.first_hour, scenario.last_hour) * HOUR for _ in range(scenario.requests))
    clock, ledger = Clock(), MemoryLedger()
    route = build_route(policy, tuple(deployments))
    providers = SimulatedProviders(clock, rng, down=route.deployments[0].id, outage=scenario.outage)
    waits, by_model = [], {}
    for arrival in arrivals:
        # One at a time: a request that arrives while another is being served waits for its turn.
        clock.now = max(clock.now, MIDNIGHT + timedelta(seconds=arrival))
        started = clock()
        try:
            answer = ask(route, BODY, lambda payload: True, ledger=ledger, send=providers, clock=clock)
            by_model[answer.deployment.id] = by_model.get(answer.deployment.id, 0) + 1
        except NoAnswer:
            pass
        waits.append((clock() - started).total_seconds() * 1000)
    return {
        'requests': len(arrivals),
        'answered': sum(by_model.values()),
        'by_model': by_model,
        'calls': len(ledger.calls),
        'rejected': sum(1 for call in ledger.calls if call.outcome == 'rate_limited'),
        'waits': waits,
    }


def compare(scenario, runs, deployments):
    """{policy: the figures of `runs` days together}"""
    # Hundreds of simulated failures are not news for the log.
    logger = logging.getLogger('ai_gateway.gateway')
    level, results = logger.level, {}
    logger.setLevel(logging.ERROR)
    try:
        for policy in POLICIES:
            days = [run_day(scenario, policy, seed, deployments) for seed in range(runs)]
            total = sum(day['requests'] for day in days)
            waits = [wait for day in days for wait in day['waits']]
            results[policy] = {
                'answered': sum(day['answered'] for day in days) / total,
                'by_model': {
                    deployment.id: sum(day['by_model'].get(deployment.id, 0) for day in days) / total
                    for deployment in deployments
                },
                'calls_per_day': sum(day['calls'] for day in days) / runs,
                'rejected_per_day': sum(day['rejected'] for day in days) / runs,
                'p50_ms': percentile(waits, 50),
                'p95_ms': percentile(waits, 95),
            }
    finally:
        logger.setLevel(level)
    return results


def markdown(results):
    """{Scenario: compare()} as the tables of docs/AI_GATEWAY.md."""
    lines = []
    for scenario, policies in results.items():
        models = list(next(iter(policies.values()))['by_model'])
        lines += [
            f'**{scenario.title}**', '',
            '| Estrategia | Contesta un modelo | ' + ' | '.join(f'`{model.split(":")[1]}`' for model in models)
            + ' | Llamadas al día | Rechazadas (429) | Espera p50 | Espera p95 |',
            '|---|' + '---:|' * (len(models) + 5),
        ]
        for policy, figures in policies.items():
            name = 'sin respaldo' if policy == NO_FALLBACK else f'`{policy}`'
            cells = [
                *(f'{share * 100:.0f} %' for share in (figures['answered'], *figures['by_model'].values())),
                f'{figures["calls_per_day"]:.0f}',
                f'{figures["rejected_per_day"]:.1f}'.replace('.', ','),
                *(f'{figures[wait]:,.0f} ms'.replace(',', '.') for wait in ('p50_ms', 'p95_ms')),
            ]
            lines.append(f'| {name} | {" | ".join(cells)} |')
        lines.append('')
    return '\n'.join(lines)
