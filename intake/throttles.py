from rest_framework.throttling import UserRateThrottle


class IntakeThrottle(UserRateThrottle):
    """10 a minute per user ('intake' in the settings). The daily limit on model calls is in the service."""

    scope = 'intake'


class AIQualityThrottle(UserRateThrottle):
    """30 a minute per administrator: each call reads every log of the range."""

    scope = 'ai_quality'
    rate = '30/min'
