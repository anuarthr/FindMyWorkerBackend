"""
Tests de core/throttles.py: los límites por dirección cuentan la que escribe Cloudflare.

Cubre:
- Todos los límites de la API leen esa dirección
- Lo que se usa sin sesión gasta el límite de su dirección, y no el de otra
- El registro del servidor dice una vez si la cabecera llega, y nunca la dirección

Los bloques IPv6 y lo que cuenta sin la cabecera están con el registro de cuentas, en
users/tests/test_account_limits.py.
"""
import logging
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

from django.core.cache import cache
from django.test import SimpleTestCase
from rest_framework.schemas.generators import EndpointEnumerator
from rest_framework.test import APIRequestFactory, APISimpleTestCase

from core.throttles import AnonRateThrottle, log_header

VISITOR = '203.0.113.7'
ANOTHER = '203.0.113.8'


class AddressTests(APISimpleTestCase):

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def ask(self, url, address, forwarded):
        """Una petición incompleta, que cuenta igual y no llega a la base."""
        return self.client.post(
            url, {}, format='json', HTTP_CF_CONNECTING_IP=address, HTTP_X_FORWARDED_FOR=forwarded
        ).status_code

    def test_every_limit_of_the_api_reads_it(self):
        """También los que piden sesión, que mientras la pidan cuentan por usuario"""
        request = APIRequestFactory().get('/', HTTP_CF_CONNECTING_IP=VISITOR, HTTP_X_FORWARDED_FOR=ANOTHER)
        read = {}
        for path, method, callback in EndpointEnumerator().get_api_endpoints():
            view = callback.cls(**callback.initkwargs)
            view.request = APIRequestFactory().generic(method, path)
            for throttle in view.get_throttles():
                read[f'{type(throttle).__module__}.{type(throttle).__name__}'] = throttle.get_ident(request)

        self.assertIn('users.throttles.RegisterThrottle', read)
        self.assertEqual({limit: address for limit, address in read.items() if address != VISITOR}, {})

    def test_each_address_spends_its_own_limit(self):
        """Diga lo que diga X-Forwarded-For"""
        for limit, url in {
            'anon': '/api/auth/refresh/',
            'password_reset': '/api/auth/password-reset/',
            'password_reset_confirm': '/api/auth/password-reset-confirm/',
            'recommendation_search': '/api/users/workers/recommend/',
            'recommendation_feedback': f'/api/users/workers/recommend/{uuid4()}/click/',
        }.items():
            with self.subTest(limit), patch.dict(AnonRateThrottle.THROTTLE_RATES, {limit: '2/hour'}):
                answers = [self.ask(url, VISITOR, forwarded=f'192.0.2.{number}') for number in range(3)]

                self.assertEqual(answers, [400, 400, 429])
                self.assertEqual(self.ask(url, ANOTHER, forwarded='192.0.2.0'), 400)


class HeaderLogTests(SimpleTestCase):

    def test_the_log_says_once_whether_the_header_arrives(self):
        """Lo que se lee en la consola del servidor, sin ninguna dirección"""
        log_header.cache_clear()  # como en un proceso recién arrancado
        with patch.object(logging.getHandlerByName('console'), 'stream', StringIO()) as console:
            for header in ('', VISITOR, 'no es una IP', ANOTHER):
                AnonRateThrottle().get_ident(APIRequestFactory().get('/', HTTP_CF_CONNECTING_IP=header))

        self.assertEqual(
            [line.split(' ', 3)[3] for line in console.getvalue().splitlines()],
            [
                'Limits by address: requests come without a valid CF-Connecting-IP',
                'Limits by address: requests come with a valid CF-Connecting-IP',
            ],
        )
