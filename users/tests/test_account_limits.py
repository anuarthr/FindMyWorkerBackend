"""
Tests de los límites de entrar, registrarse y pedir otra contraseña.

Cubre:
- Tras cinco contraseñas equivocadas la cuenta espera, venga de donde venga la petición
- Entrar bien, una petición incompleta o un fallo del servidor no gastan intentos
- Cada cuenta tiene su contador, y da igual cómo se escriba el correo
- El 429 es el mismo exista o no la cuenta
- Las cuentas de demostración no se bloquean
- La entrada del admin de Django suma en el mismo contador, y su página dice cuánto hay que esperar
- Quien se registra o elige otra contraseña puede entrar enseguida
- Los enlaces para elegir otra contraseña se cuentan por correo de destino
- El registro se cuenta por dirección, con sesión o sin ella
- Los correos no quedan escritos en la caché ni en el registro del servidor
- Los contadores tienen su propia caché, y la web puede leer cuánto hay que esperar

Los números de cada límite los comprueba core/test_rate_limits_doc.py con la documentación.
"""
import importlib.util
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.cache import cache, caches
from django.core.cache.backends import locmem
from django.db import OperationalError
from django.test import SimpleTestCase, override_settings
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed, Throttled
from rest_framework.test import APITestCase

from users.account_limits import AccountLimit, login_failures, password_reset_requests

User = get_user_model()

LOGIN_URL = '/api/auth/login/'
ADMIN_LOGIN_URL = '/admin/login/'
REGISTER_URL = '/api/auth/register/'
RESET_URL = '/api/auth/password-reset/'
RESET_CONFIRM_URL = '/api/auth/password-reset-confirm/'
PASSWORD = 'ClaveSegura123'

OK = status.HTTP_200_OK
BAD_REQUEST = status.HTTP_400_BAD_REQUEST
UNAUTHORIZED = status.HTTP_401_UNAUTHORIZED
TOO_MANY = status.HTTP_429_TOO_MANY_REQUESTS


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class LimitTestCase(APITestCase):
    """Contadores a cero y un reloj que avanza un segundo con cada uso."""

    def setUp(self):
        for each in caches.all():
            each.clear()
            self.addCleanup(each.clear)
        self.now = time.time()
        clock = patch.object(AccountLimit, 'timer', side_effect=self._tick)
        clock.start()
        self.addCleanup(clock.stop)
        self.ana = User.objects.create_user(email='ana@test.com', password=PASSWORD)

    def _tick(self):
        self.now += 1
        return self.now

    def login(self, email='ana@test.com', password=PASSWORD, **headers):
        return self.client.post(LOGIN_URL, {'email': email, 'password': password}, format='json', **headers)

    def fail_login(self, times=1, email='ana@test.com', **headers):
        """Prueba contraseñas equivocadas, que el servidor comprueba y rechaza."""
        for _ in range(times):
            response = self.login(email, 'no es esta', **headers)
            self.assertEqual(response.status_code, UNAUTHORIZED, response.data)

    def ask_for_a_link(self, email, address):
        return self.client.post(RESET_URL, {'email': email}, format='json', HTTP_X_FORWARDED_FOR=address)

    def assertSameAnswer(self, first, second):
        self.assertEqual(first.status_code, second.status_code)
        self.assertEqual(first.data, second.data)
        self.assertEqual(dict(first.items()), dict(second.items()))


class LoginLimitTests(LimitTestCase):
    """Las contraseñas equivocadas se cuentan por cuenta"""

    def test_after_the_last_attempt_the_account_waits(self):
        """Ni siquiera la contraseña buena entra, y la respuesta dice cuánto falta"""
        self.fail_login(login_failures.times)

        response = self.login()

        self.assertEqual(response.status_code, TOO_MANY)
        # El primer fallo caduca antes que los demás, y desde él han pasado tantos segundos
        # como intentos.
        self.assertEqual(int(response['Retry-After']), login_failures.seconds - login_failures.times)

    def test_another_address_does_not_start_a_new_count(self):
        for number in range(login_failures.times):
            self.fail_login(HTTP_X_FORWARDED_FOR=f'203.0.113.{number}', HTTP_CF_CONNECTING_IP=f'203.0.113.{number}')

        response = self.login(HTTP_X_FORWARDED_FOR='198.51.100.1', HTTP_CF_CONNECTING_IP='198.51.100.1')

        self.assertEqual(response.status_code, TOO_MANY)

    def test_logging_in_spends_nothing_and_forgives_nothing(self):
        self.fail_login(login_failures.times - 1)
        for _ in range(login_failures.times + 1):
            self.assertEqual(self.login().status_code, OK)
        self.fail_login()

        response = self.login()

        self.assertEqual(response.status_code, TOO_MANY)
        # El fallo más antiguo sigue siendo el primero: entrar solo devuelve su propio intento.
        since_the_first = 2 * login_failures.times + 1
        self.assertEqual(int(response['Retry-After']), login_failures.seconds - since_the_first)

    def test_requests_that_check_no_password_spend_nothing(self):
        """Una petición incompleta o un fallo de la base no dicen nada de la contraseña"""
        self.client.raise_request_exception = False
        for _ in range(login_failures.times + 1):
            self.assertEqual(self.login(password='').status_code, BAD_REQUEST)
        with patch('rest_framework_simplejwt.serializers.authenticate', side_effect=OperationalError('sin base')):
            for _ in range(login_failures.times + 1):
                self.assertEqual(self.login().status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)

        self.assertEqual(self.login().status_code, OK)

    def test_one_account_does_not_block_another(self):
        User.objects.create_user(email='beto@test.com', password=PASSWORD)
        self.fail_login(login_failures.times)

        self.assertEqual(self.login().status_code, TOO_MANY)
        self.assertEqual(self.login('beto@test.com').status_code, OK)

    def test_every_way_of_typing_the_email_shares_the_count(self):
        """
        Mayúsculas, espacios y las letras que PostgreSQL junta al comparar y lower() no: la «ı»
        sin punto (U+0131) con la «i», y la «ſ» larga (U+017F) con la «s».
        """
        ways = [
            'LUIS@test.com',
            ' luis@Test.com ',
            f'lu{chr(0x131)}s@test.com',
            f'lui{chr(0x17F)}@test.com',
            'Luis@TEST.com',
        ]
        self.assertEqual(len(ways), login_failures.times)
        for typed in ways:
            self.fail_login(email=typed)

        self.assertEqual(self.login('luis@test.com').status_code, TOO_MANY)

    def test_the_429_does_not_tell_whether_the_account_exists(self):
        answers = []
        for email in ('ana@test.com', 'nadie@test.com'):
            self.fail_login(login_failures.times, email)
            answers.append(self.login(email))

        self.assertEqual(answers[0].status_code, TOO_MANY)
        self.assertSameAnswer(*answers)

    def test_trying_while_waiting_does_not_make_the_wait_longer(self):
        self.fail_login(login_failures.times)
        first_failure = self.now - login_failures.times + 1
        for _ in range(3):
            self.assertEqual(self.login().status_code, TOO_MANY)

        self.now = first_failure + login_failures.seconds - 2
        self.assertEqual(self.login().status_code, TOO_MANY)
        self.assertEqual(self.login().status_code, OK)

    def test_demo_accounts_do_not_wait(self):
        """Su contraseña es pública y las comparten muchos visitantes"""
        User.objects.create_user(email='demo@test.com', password=PASSWORD, is_demo=True)
        for typed in ('demo@test.com', 'DEMO@test.com'):
            self.fail_login(login_failures.times + 1, typed)

        self.assertEqual(self.login('demo@test.com').status_code, OK)

    def test_choosing_another_password_ends_the_wait(self):
        self.fail_login(login_failures.times)
        self.assertEqual(self.login().status_code, TOO_MANY)

        confirmed = self.client.post(RESET_CONFIRM_URL, {
            'uid': urlsafe_base64_encode(force_bytes(self.ana.pk)),
            'token': default_token_generator.make_token(self.ana),
            'new_password': 'OtraClave789',
            'confirm_password': 'OtraClave789',
        }, format='json')

        self.assertEqual(confirmed.status_code, OK)
        self.assertEqual(self.login(password='OtraClave789').status_code, OK)

    def test_an_invalid_link_does_not_end_the_wait(self):
        self.fail_login(login_failures.times)

        refused = self.client.post(RESET_CONFIRM_URL, {
            'uid': urlsafe_base64_encode(force_bytes(self.ana.pk)),
            'token': 'no-es-un-token',
            'new_password': 'OtraClave789',
            'confirm_password': 'OtraClave789',
        }, format='json')

        self.assertEqual(refused.status_code, BAD_REQUEST)
        self.assertEqual(self.login().status_code, TOO_MANY)

    def test_registering_ends_the_wait(self):
        """Quien probó a entrar antes de tener cuenta entra en cuanto se registra"""
        account = {'email': 'nueva@test.com', 'password': PASSWORD}
        self.fail_login(login_failures.times, account['email'])

        registered = self.client.post(REGISTER_URL, account, format='json')

        self.assertEqual(registered.status_code, status.HTTP_201_CREATED)
        self.assertEqual(self.login(account['email']).status_code, OK)

    def test_trying_to_register_an_existing_email_does_not_end_the_wait(self):
        self.fail_login(login_failures.times)

        refused = self.client.post(REGISTER_URL, {'email': 'ANA@test.com', 'password': PASSWORD}, format='json')

        self.assertEqual(refused.status_code, BAD_REQUEST)
        self.assertEqual(self.login().status_code, TOO_MANY)


class AdminLoginLimitTests(LimitTestCase):
    """La entrada del admin de Django suma en el mismo contador que la de la API"""

    def setUp(self):
        super().setUp()
        User.objects.create_user(email='jefa@test.com', password=PASSWORD, is_staff=True)

    def enter(self, email='jefa@test.com', password=PASSWORD, **headers):
        return self.client.post(ADMIN_LOGIN_URL, {'username': email, 'password': password}, **headers)

    def assertEnters(self, response):
        self.assertEqual(response.status_code, status.HTTP_302_FOUND)

    def assertRefused(self, response, code):
        """La página vuelve a salir con un solo aviso, el que se espera."""
        self.assertEqual(response.status_code, OK)
        self.assertEqual([error.code for error in response.context['form'].non_field_errors().as_data()], [code])

    def test_the_attempts_of_both_doors_add_up(self):
        """Y al llegar al límite se cierran las dos, también para la contraseña buena"""
        # El formulario quita los espacios y cambia las letras de ancho completo por las normales.
        ways = ['jefa@test.com', 'JEFA@test.com', ' jefa@Test.com ', 'ｊefa@test.com']
        self.fail_login(login_failures.times - len(ways), 'jefa@test.com')
        for typed in ways:
            self.assertRefused(self.enter(typed, 'no es esta'), 'invalid_login')

        self.assertRefused(self.enter(), 'too_many_attempts')
        self.assertEqual(self.login('jefa@test.com').status_code, TOO_MANY)

    def test_the_page_says_how_long_to_wait(self):
        """En el idioma del navegador, y contando un minuto empezado como entero"""
        self.fail_login(login_failures.times, 'jefa@test.com')
        first_failure = self.now - login_failures.times + 1

        minutes = login_failures.seconds // 60
        self.assertContains(self.enter(), f'Vuelve a intentarlo en {minutes} min.')
        self.assertContains(self.enter(HTTP_ACCEPT_LANGUAGE='en'), f'Try again in {minutes} min.')

        self.now = first_failure + login_failures.seconds - 2
        self.assertContains(self.enter(), 'Vuelve a intentarlo en 1 min.')
        self.assertEnters(self.enter())

    def test_the_page_does_not_tell_whether_the_account_exists(self):
        pages = []
        for email in ('jefa@test.com', 'nadie@test.com'):
            for _ in range(login_failures.times):
                self.assertRefused(self.enter(email, 'no es esta'), 'invalid_login')
            response = self.enter(email)
            self.assertRefused(response, 'too_many_attempts')
            page = re.sub(r'name="csrfmiddlewaretoken" value="\w+"', '', response.content.decode())
            pages.append(page.replace(email, ''))

        self.assertEqual(*pages)

    def test_entering_spends_nothing(self):
        for _ in range(login_failures.times + 1):
            self.assertEnters(self.enter())

        self.assertEqual(self.login('jefa@test.com').status_code, OK)

    def test_forms_that_check_no_password_spend_nothing(self):
        """Un formulario incompleto o un fallo de la base no dicen nada de la contraseña"""
        self.client.raise_request_exception = False
        for _ in range(login_failures.times + 1):
            self.assertIn('password', self.enter(password='').context['form'].errors)
            self.assertIn('username', self.enter(email='').context['form'].errors)
        with patch('django.contrib.auth.forms.authenticate', side_effect=OperationalError('sin base')):
            for _ in range(login_failures.times + 1):
                self.assertEqual(self.enter().status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)

        self.assertEnters(self.enter())

    def test_a_right_password_never_counts(self):
        """Quien no es staff no entra al admin, pero no se equivocó de contraseña"""
        for _ in range(login_failures.times + 1):
            self.assertRefused(self.enter('ana@test.com'), 'invalid_login')

        self.assertEqual(self.login('ana@test.com').status_code, OK)

    def test_demo_accounts_wait_here_and_not_in_the_api(self):
        """Al admin no entran, y a la API siguen entrando sus visitantes"""
        User.objects.create_user(email='demo@test.com', password=PASSWORD, is_staff=True, is_demo=True)
        for _ in range(login_failures.times):
            self.assertRefused(self.enter('demo@test.com', 'no es esta'), 'invalid_login')

        self.assertRefused(self.enter('demo@test.com'), 'too_many_attempts')
        self.assertEqual(self.login('demo@test.com').status_code, OK)


class PasswordResetLimitTests(LimitTestCase):
    """Los enlaces para elegir otra contraseña se cuentan por correo de destino"""

    def test_an_inbox_receives_a_few_links(self):
        """Desde direcciones distintas y con el correo escrito de otra manera, también"""
        for number in range(password_reset_requests.times):
            typed = 'ANA@test.com' if number % 2 else 'ana@test.com'
            self.assertEqual(self.ask_for_a_link(typed, f'203.0.113.{number}').status_code, OK)

        response = self.ask_for_a_link('ana@test.com', '198.51.100.1')

        self.assertEqual(response.status_code, TOO_MANY)
        self.assertEqual(len(mail.outbox), password_reset_requests.times)

    def test_one_inbox_does_not_block_another(self):
        User.objects.create_user(email='beto@test.com', password=PASSWORD)
        for number in range(password_reset_requests.times):
            self.ask_for_a_link('ana@test.com', f'203.0.113.{number}')

        self.assertEqual(self.ask_for_a_link('beto@test.com', '198.51.100.1').status_code, OK)
        self.assertEqual(mail.outbox[-1].to, ['beto@test.com'])

    def test_the_429_does_not_tell_whether_the_account_exists(self):
        answers = []
        for net, email in enumerate(('ana@test.com', 'nadie@test.com')):
            for number in range(password_reset_requests.times):
                self.assertEqual(self.ask_for_a_link(email, f'10.0.{net}.{number}').status_code, OK)
            answers.append(self.ask_for_a_link(email, f'10.0.{net}.99'))

        self.assertEqual(answers[0].status_code, TOO_MANY)
        self.assertSameAnswer(*answers)

    def test_links_and_passwords_are_counted_apart(self):
        """Pedir el enlace no gasta intentos de entrar, ni al revés"""
        self.fail_login(login_failures.times)

        self.assertEqual(self.ask_for_a_link('ana@test.com', '203.0.113.1').status_code, OK)


class RegisterLimitTests(LimitTestCase):
    """El registro se cuenta por dirección"""

    times = int(settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['register'].split('/')[0])

    def register(self, **headers):
        """Un registro incompleto, que cuenta igual y no crea nada."""
        return self.client.post(REGISTER_URL, {}, format='json', **headers).status_code

    def test_an_address_can_register_a_few_times(self):
        """Cuenta la dirección que escribe Cloudflare, diga lo que diga X-Forwarded-For"""
        for number in range(self.times):
            answer = self.register(HTTP_CF_CONNECTING_IP='203.0.113.7', HTTP_X_FORWARDED_FOR=f'192.0.2.{number}')
            self.assertEqual(answer, BAD_REQUEST)

        self.assertEqual(
            self.register(HTTP_CF_CONNECTING_IP='203.0.113.7', HTTP_X_FORWARDED_FOR='192.0.2.99'), TOO_MANY,
        )
        self.assertEqual(
            self.register(HTTP_CF_CONNECTING_IP='203.0.113.8', HTTP_X_FORWARDED_FOR='192.0.2.1'), BAD_REQUEST,
        )

    def test_a_session_does_not_start_a_new_count(self):
        for _ in range(self.times):
            self.register(HTTP_CF_CONNECTING_IP='203.0.113.7')

        self.client.force_authenticate(user=self.ana)

        self.assertEqual(self.register(HTTP_CF_CONNECTING_IP='203.0.113.7'), TOO_MANY)

    def test_an_ipv6_connection_counts_as_one(self):
        """Quien se conecta por IPv6 recibe un bloque /64 entero"""
        for number in range(self.times):
            self.register(HTTP_CF_CONNECTING_IP=f'2001:db8:1:1::{number:x}')

        self.assertEqual(self.register(HTTP_CF_CONNECTING_IP='2001:db8:1:1:ffff::1'), TOO_MANY)
        self.assertEqual(self.register(HTTP_CF_CONNECTING_IP='2001:db8:1:2::1'), BAD_REQUEST)

    def test_without_cloudflare_it_counts_like_the_other_limits(self):
        for _ in range(self.times):
            self.register(REMOTE_ADDR='203.0.113.7')

        self.assertEqual(self.register(REMOTE_ADDR='203.0.113.7'), TOO_MANY)
        self.assertEqual(self.register(REMOTE_ADDR='203.0.113.7', HTTP_CF_CONNECTING_IP='no es una IP'), TOO_MANY)
        self.assertEqual(self.register(REMOTE_ADDR='203.0.113.8'), BAD_REQUEST)

    def test_a_full_general_cache_does_not_start_a_new_count(self):
        for _ in range(self.times):
            self.register()
        for number in range(1000):
            cache.set(f'otra-cosa-{number}', number)

        self.assertEqual(self.register(), TOO_MANY)


class CounterTests(LimitTestCase):
    """Dónde y cómo se guardan los contadores"""

    def test_an_attempt_counts_while_it_is_being_checked(self):
        """Si no, todos los que llegan a la vez pasarían antes de que falle el primero"""
        attempts = [login_failures.counting('ana@test.com', AuthenticationFailed) for _ in range(login_failures.times)]
        for attempt in attempts:
            attempt.__enter__()

        with self.assertRaises(Throttled):
            login_failures.take('ana@test.com')

        for attempt in attempts:
            attempt.__exit__(None, None, None)
        self.assertEqual(self.login().status_code, OK)

    def test_two_requests_never_read_the_same_count(self):
        """Con una caché lenta y muchos hilos pasan justo los que caben"""
        read = locmem.LocMemCache.get

        def slow_read(*args, **kwargs):
            value = read(*args, **kwargs)
            time.sleep(0.01)
            return value

        def attempt(_):
            try:
                login_failures.take('ana@test.com')
            except Throttled:
                return False
            return True

        threads = 3 * login_failures.times
        with patch.object(locmem.LocMemCache, 'get', slow_read), ThreadPoolExecutor(threads) as pool:
            passed = sum(pool.map(attempt, range(threads)))

        self.assertEqual(passed, login_failures.times)

    def test_the_emails_are_never_written(self):
        messages = []
        handler = logging.Handler()
        handler.emit = lambda record: messages.append(record.getMessage())
        for name in (None, 'django', 'users'):
            logger = logging.getLogger(name)
            logger.addHandler(handler)
            self.addCleanup(logger.removeHandler, handler)

        self.fail_login(login_failures.times)
        self.assertEqual(self.login().status_code, TOO_MANY)
        for number in range(password_reset_requests.times + 1):
            self.ask_for_a_link('ana@test.com', f'203.0.113.{number}')

        stored = repr(locmem._caches)
        self.assertIn('login-failures', stored)
        self.assertIn('password-reset', stored)
        self.assertIn('Too Many Requests', '\n'.join(messages))
        for written in (stored, '\n'.join(messages)):
            self.assertNotIn('ana@', written.casefold())
            self.assertNotIn('test.com', written.casefold())

    def test_there_is_room_for_many_accounts(self):
        """Una caché guarda 300 entradas si no se le dice otra cosa, y aquí hay una por correo"""
        self.fail_login(login_failures.times)
        blocked_at = self.now
        for number in range(1000):
            login_failures.take(f'{number}@test.com')
        self.now = blocked_at

        self.assertEqual(self.login().status_code, TOO_MANY)

    def test_the_web_can_read_how_long_to_wait(self):
        self.fail_login(login_failures.times)

        response = self.login(HTTP_ORIGIN=settings.CORS_ALLOWED_ORIGINS[0])

        self.assertIn('Retry-After', response)
        self.assertIn('retry-after', response['Access-Control-Expose-Headers'])


class LimitCacheSettingsTests(SimpleTestCase):
    """core/settings.py da su propia caché a los límites, con Redis y sin él"""

    def test_the_limits_have_their_own_cache(self):
        path = Path(settings.BASE_DIR) / 'core' / 'settings.py'
        for use_redis in ('False', 'True'):
            with self.subTest(use_redis=use_redis):
                spec = importlib.util.spec_from_file_location('settings_under_test', path)
                loaded = importlib.util.module_from_spec(spec)
                with patch.dict(os.environ, USE_REDIS=use_redis, REDIS_URL='redis://127.0.0.1:1/0'):
                    spec.loader.exec_module(loaded)

                general, limits = loaded.CACHES['default'], loaded.CACHES['account_limits']
                self.assertEqual(general['BACKEND'], limits['BACKEND'])
                self.assertNotEqual(
                    (general['LOCATION'], general.get('KEY_PREFIX')),
                    (limits['LOCATION'], limits.get('KEY_PREFIX')),
                )
