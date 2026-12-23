"""
Who answers first among the deployments that can take the request.

Each strategy sorts them; the gateway asks the first and, if it fails, sorts
again the ones left. The order of the route breaks every tie. The names of
the usual gateways (LiteLLM, OmniRoute) for the same ideas are in
docs/AI_GATEWAY.md.
"""
from statistics import median

from .state import OK, used_share

# lowest_latency looks at this many answers of each deployment.
LATENCY_SAMPLE = 20


def priority(deployments, calls):
    """Always the first one that can: the best measured, while it has quota."""
    return list(deployments)


def round_robin(deployments, calls):
    """The one that has gone longest without a call."""
    # Two groups, never asked and asked, so that no date is compared with None.
    return sorted(deployments, key=lambda deployment: (
        (1, calls[deployment.id][-1].started_at.timestamp()) if calls[deployment.id] else (0, 0.0)
    ))


def most_quota_left(deployments, calls):
    """The one with the largest part of its day left."""
    return sorted(deployments, key=lambda deployment: used_share(deployment, calls[deployment.id]))


def lowest_latency(deployments, calls):
    """The fastest in its last answers. One without answers goes first: that is how it gets measured."""
    def usual(deployment):
        times = [call.latency_ms for call in calls[deployment.id] if call.outcome == OK][-LATENCY_SAMPLE:]
        return median(times) if times else 0.0
    return sorted(deployments, key=usual)


STRATEGIES = {
    strategy.__name__: strategy for strategy in (priority, round_robin, most_quota_left, lowest_latency)
}
