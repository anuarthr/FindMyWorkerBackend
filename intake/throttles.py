from rest_framework.throttling import UserRateThrottle


class IntakeThrottle(UserRateThrottle):
    """10 a minute per user ('intake' in the settings). The daily limit on model calls is in the service."""

    scope = 'intake'
