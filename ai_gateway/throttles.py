from rest_framework.throttling import UserRateThrottle


class GatewayPanelThrottle(UserRateThrottle):
    """30 a minute per administrator: each request reads every call of the range."""

    scope = 'ai_gateway'
    rate = '30/min'
