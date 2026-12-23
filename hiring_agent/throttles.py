from rest_framework.throttling import UserRateThrottle


class AgentThrottle(UserRateThrottle):
    """10 a minute per user ('agent' in the settings). The daily limits of the model are in service.py and ai_gateway."""

    scope = 'agent'
