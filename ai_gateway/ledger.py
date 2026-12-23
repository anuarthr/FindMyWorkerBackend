"""
Where the calls are written down, and where the gateway reads them back to decide.

DatabaseLedger is the one in use: PostgreSQL, one row per call. Its size is
bounded by the quotas themselves, a few hundred rows a day, so each decision
reads the last 24 hours and needs no counters. With paid quotas (thousands of
calls a minute) the counts would move to Redis; the interface would not change.
"""
from .models import ModelCall
from .state import PENDING, Call

CALL_FIELDS = (
    'deployment', 'started_at', 'outcome', 'http_status', 'latency_ms',
    'reserved_tokens', 'input_tokens', 'output_tokens', 'retry_at',
)


class DatabaseLedger:

    def recent(self, deployments, since):
        """{deployment id: its calls after `since`, oldest first}, with an empty list for the ones without calls."""
        calls = {deployment.id: [] for deployment in deployments}
        rows = (
            ModelCall.objects.filter(deployment__in=list(calls), started_at__gt=since)
            .order_by('started_at').values(*CALL_FIELDS)
        )
        for row in rows:
            calls[row['deployment']].append(Call(**row))
        return calls

    def open(self, request_id, route, deployment, attempt, reserved_tokens, now):
        """
        Write the call down before making it, so that the requests that arrive meanwhile count it.

        Two requests that decide at the same instant can both take the last slot.
        The daily limits are below the provider's for that, among other things.
        """
        return ModelCall.objects.create(
            request_id=request_id, route=route, attempt=attempt, started_at=now,
            deployment=deployment.id, provider=deployment.provider, request_model=deployment.model,
            reserved_tokens=reserved_tokens,
        ).pk

    def close(self, ticket, outcome, latency_ms, http_status=None, input_tokens=0, output_tokens=0,
              response_model='', retry_at=None, remaining_requests=None):
        ModelCall.objects.filter(pk=ticket).update(
            outcome=outcome, latency_ms=latency_ms, http_status=http_status, input_tokens=input_tokens,
            output_tokens=output_tokens, response_model=response_model, retry_at=retry_at,
            remaining_requests=remaining_requests,
        )

    def turn_away(self, request_id, route, reason, now):
        """A request nobody could take: one row without a deployment, so that the panel sees the demand it lost."""
        ModelCall.objects.create(request_id=request_id, route=route, attempt=0, started_at=now, outcome=reason)


class MemoryLedger:
    """The same thing in a list, for what runs without a database: the simulation and the tests."""

    def __init__(self, calls=()):
        self.calls = list(calls)
        self.turned_away = []

    def recent(self, deployments, since):
        return {
            deployment.id: [call for call in self.calls if call.deployment == deployment.id and call.started_at > since]
            for deployment in deployments
        }

    def open(self, request_id, route, deployment, attempt, reserved_tokens, now):
        call = Call(deployment.id, now, PENDING, reserved_tokens=reserved_tokens)
        self.calls.append(call)
        return call

    def close(self, ticket, outcome, latency_ms, http_status=None, input_tokens=0, output_tokens=0,
              response_model='', retry_at=None, remaining_requests=None):
        ticket.outcome, ticket.latency_ms, ticket.http_status = outcome, latency_ms, http_status
        ticket.input_tokens, ticket.output_tokens, ticket.retry_at = input_tokens, output_tokens, retry_at

    def turn_away(self, request_id, route, reason, now):
        self.turned_away.append(reason)
