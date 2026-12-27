"""
Los límites de peticiones de REST framework, contando la dirección que escribe Cloudflare.

Las vistas usan estas clases y no las originales, también las que piden sesión: si un día una
se abre sin ella, ya cuenta igual que las demás. Lo comprueba core/test_throttles.py.
"""
import functools
import logging
from ipaddress import ip_address, ip_network

from rest_framework import throttling

logger = logging.getLogger(__name__)


@functools.cache
def log_header(valid):
    """Deja en el registro, una sola vez por proceso, si la cabecera llega. Nunca la dirección."""
    logger.info('Limits by address: requests come %s a valid CF-Connecting-IP', 'with' if valid else 'without')


class CloudflareAddressMixin:

    def get_ident(self, request):
        """
        La dirección que escribe Cloudflare, que en Render va delante del servidor.

        Donde esa cabecera no llega (en local, en las pruebas) vale la de REST framework.
        """
        try:
            address = ip_address(request.META.get('HTTP_CF_CONNECTING_IP', ''))
        except ValueError:
            log_header(False)
            return super().get_ident(request)
        log_header(True)
        if address.version == 6:
            # Una conexión IPv6 recibe un bloque /64 entero, no una sola dirección.
            return str(ip_network((address, 64), strict=False))
        return str(address)


class SimpleRateThrottle(CloudflareAddressMixin, throttling.SimpleRateThrottle):
    """Para un límite que decide por su cuenta qué cuenta (get_cache_key)."""


class AnonRateThrottle(CloudflareAddressMixin, throttling.AnonRateThrottle):
    """Sin sesión, por dirección. Con ella no cuenta."""


class UserRateThrottle(CloudflareAddressMixin, throttling.UserRateThrottle):
    """Con sesión, por usuario. Sin ella, por dirección."""


class ScopedRateThrottle(CloudflareAddressMixin, throttling.ScopedRateThrottle):
    """Como UserRateThrottle, con el límite que la vista nombra en throttle_scope."""
