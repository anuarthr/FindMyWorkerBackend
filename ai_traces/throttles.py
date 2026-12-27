from core.throttles import UserRateThrottle


class TracesThrottle(UserRateThrottle):
    """60 a minute per administrator: opening one trace after another is one request each."""

    scope = 'ai_traces'
    rate = '60/min'
