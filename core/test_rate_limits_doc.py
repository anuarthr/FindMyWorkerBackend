"""
La tabla de límites de docs/FRONTEND_API_SPEC.md (sección 12) dice lo mismo que el código.

Recorre todas las rutas de la API: un límite nuevo, uno que cambia o uno que desaparece hacen
fallar esta prueba hasta que la tabla lo diga.
"""
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from rest_framework.schemas.generators import EndpointEnumerator
from rest_framework.settings import api_settings
from rest_framework.test import APIRequestFactory
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

from users.account_limits import login_failures, password_reset_requests

GUIDE = Path(settings.BASE_DIR) / 'docs' / 'FRONTEND_API_SPEC.md'
SECONDS = {'minuto': 60, 'minutos': 60, 'hora': 3600, 'horas': 3600}


def limits_in_the_guide():
    """Las filas de la tabla: {'POST /api/auth/register/': [(20, 3600)], ...}"""
    section = GUIDE.read_text(encoding='utf-8').split('\n## 12. ')[1].split('\n## ')[0]
    rows = [line.strip('|').split('|') for line in section.splitlines() if line.startswith('|')]
    limits = {}
    for endpoint, amount, period, _ in rows[2:]:  # sin la cabecera ni la línea de guiones
        limit = limits.setdefault(endpoint.strip(' `'), [])
        if amount.strip() != 'sin límite':
            number, unit = period.split()
            limit.append((int(amount.split()[0]), int(number) * SECONDS[unit]))
    return limits


def limits_in_the_code():
    """Lo mismo, sacado de cada vista. Las que solo tienen el límite general no salen."""
    limits = {
        'Los demás, con sesión': [_limit(UserRateThrottle())],
        'Los demás, sin sesión': [_limit(AnonRateThrottle())],
    }
    for path, method, callback in EndpointEnumerator().get_api_endpoints():
        view = callback.cls(**callback.initkwargs)
        view.request = APIRequestFactory().generic(method, path)
        throttles = view.get_throttles()
        if [type(throttle) for throttle in throttles] != api_settings.DEFAULT_THROTTLE_CLASSES:
            limits[f'{method} {path}'] = [_limit(throttle, view) for throttle in throttles]
    # Los que cuentan por cuenta no son throttles de la vista (users/account_limits.py).
    for endpoint, limit in {
        'POST /api/auth/login/': login_failures,
        'POST /api/auth/password-reset/': password_reset_requests,
    }.items():
        limits.setdefault(endpoint, []).append((limit.times, limit.seconds))
    return limits


def _limit(throttle, view=None):
    # ScopedRateThrottle lee el nombre de su límite en la vista, y lo hace en cada petición.
    if not hasattr(throttle, 'num_requests'):
        return throttle.parse_rate(throttle.THROTTLE_RATES[view.throttle_scope])
    return throttle.num_requests, throttle.duration


class RateLimitTableTests(SimpleTestCase):

    def test_the_guide_and_the_code_say_the_same(self):
        self.maxDiff = None
        self.assertEqual(limits_in_the_guide(), limits_in_the_code())
