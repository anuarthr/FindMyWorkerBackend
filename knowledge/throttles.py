from rest_framework.throttling import UserRateThrottle


class KnowledgeThrottle(UserRateThrottle):
    """20 a minute per user: with a provider, each question is a call that spends its free quota."""

    scope = 'knowledge'
    rate = '20/min'
