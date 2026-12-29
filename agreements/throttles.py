from core.throttles import UserRateThrottle


class AgreementsThrottle(UserRateThrottle):
    """5 a minute per user. The limit that protects the other features is in the gateway's route."""

    scope = 'agreements'
    rate = '5/min'
