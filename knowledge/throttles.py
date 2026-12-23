from rest_framework.throttling import UserRateThrottle


class KnowledgeThrottle(UserRateThrottle):
    """20 a minute per user: with a provider, each question is a call that spends its free quota."""

    scope = 'knowledge'
    rate = '20/min'


class KnowledgeAnswerThrottle(UserRateThrottle):
    """5 a minute per user. The limit that protects the other features is in the gateway's route."""

    scope = 'knowledge_answer'
    rate = '5/min'
