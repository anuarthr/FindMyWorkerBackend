"""
Custom throttling classes para el registro y el sistema de recomendación.

Los límites que cuentan por cuenta (contraseñas equivocadas y enlaces para elegir otra)
están en users/account_limits.py.

Define rate limits específicos para endpoints de ML para prevenir:
    - Abuso del sistema de recomendación
    - Sobrecarga del modelo TF-IDF
    - Queries excesivas que pueden degradar performance

Rates configurados:
    - RegisterThrottle: 20 req/hora (registro)
    - RecommendationSearchThrottle: 60 req/min (búsquedas)
    - RecommendationAnalyticsThrottle: 30 req/min (analytics)
"""
from ipaddress import ip_address, ip_network

from django.core.cache import caches
from rest_framework.throttling import AnonRateThrottle, SimpleRateThrottle, UserRateThrottle


class RegisterThrottle(SimpleRateThrottle):
    """
    Throttle para crear cuentas.

    Rate: 20 requests/hora por dirección, con sesión o sin ella

    Cuenta por dirección porque una cuenta nueva todavía no tiene otra cosa que la
    identifique: el correo puede ser distinto en cada intento.
    """
    scope = 'register'

    @property
    def cache(self):
        return caches['account_limits']

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self._address(request)}

    def _address(self, request):
        """
        La dirección que escribe Cloudflare, que en Render va delante del servidor.

        Donde esa cabecera no llega (en local, en las pruebas) vale la del resto de límites.
        """
        try:
            address = ip_address(request.META.get('HTTP_CF_CONNECTING_IP', ''))
        except ValueError:
            return self.get_ident(request)
        if address.version == 6:
            # Una conexión IPv6 recibe un bloque /64 entero, no una sola dirección.
            return str(ip_network((address, 64), strict=False))
        return str(address)


class RecommendationSearchThrottle(UserRateThrottle):
    """
    Throttle para el endpoint de búsqueda de recomendaciones.
    
    Rate: 60 requests/minuto para usuarios autenticados
    
    Este es el endpoint más usado y crítico, por lo que tiene un límite
    moderado para prevenir abuso pero permitir uso normal.
    """
    scope = 'recommendation_search'


class RecommendationSearchAnonThrottle(AnonRateThrottle):
    """
    Throttle para búsquedas de usuarios anónimos (si se permite).
    
    Rate: 20 requests/minuto para usuarios no autenticados
    
    Más restrictivo que el de usuarios autenticados para prevenir scraping.
    """
    scope = 'recommendation_search_anon'


class RecommendationFeedbackThrottle(UserRateThrottle):
    """
    Throttle para registrar clics en los resultados de una búsqueda.

    Rate: 60 requests/minuto

    Cada búsqueda guarda un solo clic, así que no hace falta más que para
    buscar; el límite evita que alguien llene la base de peticiones.
    """
    scope = 'recommendation_feedback'


class RecommendationAnalyticsThrottle(UserRateThrottle):
    """
    Throttle para el endpoint de analytics/métricas.
    
    Rate: 30 requests/minuto
    
    Más restrictivo ya que las consultas de analytics son más pesadas
    (agregaciones sobre todo el histórico de logs).
    """
    scope = 'recommendation_analytics'


class RecommendationHealthThrottle(UserRateThrottle):
    """
    Throttle para el endpoint de health check.
    
    Rate: 10 requests/minuto
    
    Muy restrictivo ya que health checks deberían ser poco frecuentes
    (típicamente desde monitoring systems).
    """
    scope = 'recommendation_health'
