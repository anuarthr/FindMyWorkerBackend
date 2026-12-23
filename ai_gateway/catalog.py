"""
The models the app can call.

A deployment is one model at one provider, with the limits the gateway keeps
it under. Its figures come from the provider's documentation, with the date
they were read. Being here is not being in use: a route takes a deployment
only after it passes the evaluation of the feature (routes.py).
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    """The most the gateway spends. None: no limit known."""

    requests_per_minute: int | None = None
    requests_per_day: int | None = None
    tokens_per_minute: int | None = None
    tokens_per_day: int | None = None


@dataclass(frozen=True)
class Deployment:
    id: str
    provider: str
    model: str
    base_url: str
    limits: Limits = Limits()
    context_window: int | None = None
    reasoning_effort: str = ''
    # US dollars per million tokens, input and output, at the provider's list price.
    list_price: tuple[float, float] | None = None


GROQ_URL = 'https://api.groq.com/openai/v1'
# Groq's free quota is 10 requests a minute, 100 a day, 8,000 tokens a minute and 200,000
# a day (https://console.groq.com/docs/rate-limits). Each model has its own: on 2026-12-23,
# with one key, the x-ratelimit-remaining-requests header said 61, 99 and 99. The daily
# requests stay at 90 because the ledger does not see the calls made elsewhere with the
# same key, such as an evaluation from a laptop.
GROQ_FREE = Limits(requests_per_minute=10, requests_per_day=90, tokens_per_minute=8_000, tokens_per_day=200_000)

# Context windows (https://console.groq.com/docs/models) and prices (each model's page), read on 2026-12-23.
CATALOG = (
    Deployment(
        id='groq:gpt-oss-20b', provider='groq', model='openai/gpt-oss-20b', base_url=GROQ_URL,
        limits=GROQ_FREE, context_window=131_072, reasoning_effort='low', list_price=(0.17, 0.36),
    ),
    Deployment(
        id='groq:gpt-oss-120b', provider='groq', model='openai/gpt-oss-120b', base_url=GROQ_URL,
        limits=GROQ_FREE, context_window=131_072, reasoning_effort='low', list_price=(0.33, 0.71),
    ),
    # Not in the default route. Groq lists it as a preview model, not meant for production,
    # and its free quota has one more limit, which is not in the table of the documentation:
    # 1,000 output tokens a minute (it is in the text of its 429, 2026-12-23).
    Deployment(
        id='groq:qwen3.8-27b', provider='groq', model='qwen/qwen3.8-27b', base_url=GROQ_URL,
        limits=GROQ_FREE, context_window=131_072, reasoning_effort='low', list_price=(0.80, 4.00),
    ),
)


def find(deployment_id):
    return next((deployment for deployment in CATALOG if deployment.id == deployment_id), None)
