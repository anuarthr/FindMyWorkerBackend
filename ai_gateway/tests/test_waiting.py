"""wait_for_room(): espera a que vuelva la cuota del minuto, si después cabe una respuesta entera."""
from dataclasses import replace
from datetime import timedelta

from django.test import SimpleTestCase

from ai_gateway.gateway import NoAnswer, ask
from ai_gateway.ledger import MemoryLedger
from ai_gateway.tokens import reserved_tokens
from ai_gateway.waiting import wait_for_room

from .helpers import BODY, Clock, FakeModels, call, chat, deployment, read, route


class WaitForRoomTests(SimpleTestCase):

    def setUp(self):
        self.clock = Clock()
        self.ledger = MemoryLedger()

    def one(self, name='a', **limits):
        """Una ruta con un solo modelo, de 1.000 tokens por minuto."""
        return route(deployment(name, **{'tokens_per_minute': 1_000, **limits}))

    def waited(self, route, needed=200, seconds=40, sleep=None):
        """Lo que espera una petición que tiene que estar contestada dentro de `seconds`."""
        began = self.clock()
        until = began + timedelta(seconds=seconds)
        wait_for_room(route, needed, until, self.ledger, self.clock, sleep or self.clock.advance)
        return (self.clock() - began).total_seconds()

    def test_with_room_it_does_not_wait(self):
        self.assertEqual(self.waited(self.one()), 0)
        self.ledger.calls = [call(ago=40, input_tokens=800)]
        self.assertEqual(self.waited(self.one()), 0)

    def test_it_waits_until_the_minute_has_room(self):
        """Lo que se gastó hace 40 segundos deja de contar dentro de 20."""
        self.ledger.calls = [call(ago=40, input_tokens=801)]
        self.assertEqual(self.waited(self.one()), 20)

    def test_it_waits_for_the_requests_of_the_minute_too(self):
        self.ledger.calls = [call(ago=50), call(ago=35)]
        self.assertEqual(self.waited(self.one(requests_per_minute=2)), 10)

    def test_it_waits_what_the_provider_asked(self):
        self.ledger.calls = [call(ago=5, outcome='rate_limited', retry_at=self.clock() + timedelta(seconds=9))]
        self.assertEqual(self.waited(self.one()), 9)

    def test_only_if_a_whole_answer_fits_afterwards(self):
        """Quedan 40 segundos y una respuesta puede tardar 12: se puede esperar 28, y 29 no."""
        for ago, seconds in ((32, 28), (31, 0)):
            with self.subTest(ago=ago):
                self.setUp()
                self.ledger.calls = [call(ago=ago, input_tokens=900)]
                self.assertEqual(self.waited(self.one()), seconds)

    def test_what_does_not_come_back_in_a_moment_is_not_waited_for(self):
        for name, calls, limits, needed in (
            # Aunque el minuto también esté lleno.
            ('the day', [call(ago=86_390), call(ago=40, input_tokens=900)], {'requests_per_day': 2}, 200),
            ('a model that fails', [call(ago=50, outcome='timeout')] * 3, {}, 200),
            ('a request that never fits', [], {}, 1_001),
        ):
            with self.subTest(name):
                self.setUp()
                self.ledger.calls = calls
                self.assertEqual(self.waited(self.one(**limits), needed), 0)

    def test_without_a_model_there_is_nothing_to_wait_for(self):
        self.assertEqual(self.waited(route()), 0)

    def test_with_several_models_it_waits_for_the_first_one_with_room(self):
        two = route(deployment('a', tokens_per_minute=1_000), deployment('b', tokens_per_minute=1_000))
        self.ledger.calls = [call('a', ago=40, input_tokens=900), call('b', ago=52, input_tokens=900)]
        self.assertEqual(self.waited(two), 8)
        # Con uno libre no espera por el otro.
        self.setUp()
        self.ledger.calls = [call('a', ago=40, input_tokens=900)]
        self.assertEqual(self.waited(two), 0)
        # Del que falla no se sabe cuándo volverá: espera por el otro.
        self.setUp()
        self.ledger.calls = [call('a', ago=50, outcome='timeout')] * 3 + [call('b', ago=52, input_tokens=900)]
        self.assertEqual(self.waited(two), 8)

    def test_it_looks_again_after_each_pause(self):
        """Mientras espera, otra función puede llevarse el sitio."""
        for more, seconds in ((7, 27), (9, 20)):
            with self.subTest(more=more):
                self.setUp()
                self.ledger.calls = [call(ago=40, input_tokens=900)]

                def sleep(pause):
                    self.clock.advance(pause)
                    if len(self.ledger.calls) == 1:
                        retry_at = self.clock() + timedelta(seconds=more)
                        self.ledger.calls.append(call(now=self.clock(), outcome='rate_limited', retry_at=retry_at))

                # 20 segundos y otros 7. Con 9 ya no cabría la respuesta, y ahí lo deja.
                self.assertEqual(self.waited(self.one(), sleep=sleep), seconds)

    def test_one_request_of_each_route_waits_at_a_time(self):
        """La segunda esperaría el mismo sitio. La de otra función gasta otro modelo, y sí espera."""
        agent, knowledge = replace(self.one('a'), name='agent'), replace(self.one('b'), name='knowledge')
        meanwhile = {}

        def sleep(pause):
            if not meanwhile:
                meanwhile['agent'] = self.waited(agent)
                meanwhile['knowledge'] = self.waited(knowledge)
            self.clock.advance(pause)

        # La otra función espera 5 segundos dentro de los 20 de la primera: el reloj es el mismo para las dos.
        self.ledger.calls = [call('b', ago=55, input_tokens=900), call('a', ago=40, input_tokens=900)]
        self.waited(agent, sleep=sleep)
        self.assertEqual(meanwhile, {'agent': 0, 'knowledge': 5})

    def test_the_next_one_can_wait_even_if_the_first_one_broke(self):
        self.ledger.calls = [call(ago=40, input_tokens=900)]

        def sleep(pause):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self.waited(self.one(), sleep=sleep)
        self.assertEqual(self.waited(self.one()), 20)

    def test_with_ask(self):
        """Como se usan juntas: después de la espera, ask() encuentra sitio."""
        self.ledger.calls = [call(ago=40, input_tokens=950)]
        models = FakeModels(self.clock, a=[chat('plomero')])
        with self.assertRaises(NoAnswer):
            ask(self.one(), BODY, read, self.ledger, models, self.clock)
        self.assertEqual(self.waited(self.one(), reserved_tokens(BODY)), 20)
        self.assertEqual(ask(self.one(), BODY, read, self.ledger, models, self.clock).value, 'plomero')
