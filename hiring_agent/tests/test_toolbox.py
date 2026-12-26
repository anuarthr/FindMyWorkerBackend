"""The agent's tools over the database (PostGIS), with the real search engine."""
import inspect

from django.core.cache import cache
from django.test import TestCase

from hiring_agent.eval.world import World
from hiring_agent.toolbox import RESULTS, REVIEWS, DatabaseToolbox
from hiring_agent.tools import Review
from orders.models import ServiceOrder
from users.models import RecommendationLog, WorkerProfile

from .helpers import make_person, make_review, make_worker


class ToolboxTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.ana = make_person('Ana')
        cls.carlos = make_worker('Carlos', bio='Destapo sanitarios. Mi celular es 300 555 0199')
        cls.marta = make_worker('Marta', zone='taganga', hourly_rate=35_000, average_rating='4.20')
        cls.ivan = make_worker('Iván', profession='MASON', bio='Trabajo con concreto y ladrillo')
        cls.rosa = make_worker('Rosa', profession='OTHER', bio='Cambio cerraduras y hago copias de llaves')
        cls.luis = make_worker('Luis', profession='OTHER', bio='Instalo aires acondicionados')

    def setUp(self):
        # The engine keeps in the cache what it learnt from the workers of another test.
        cache.clear()
        self.addCleanup(cache.clear)
        self.toolbox = DatabaseToolbox(self.ana)

    def search(self, *arguments, **options):
        return [worker.first_name for worker in self.toolbox.search(*arguments, **options)]

    def test_it_has_the_contract_of_the_world_of_the_tests(self):
        for name in ('search', 'reviews'):
            with self.subTest(tool=name):
                self.assertEqual(
                    inspect.signature(getattr(DatabaseToolbox, name)), inspect.signature(getattr(World, name)),
                )

    def test_what_a_worker_brings(self):
        worker = next(worker for worker in self.toolbox.search('sanitario tapado') if worker.id == self.carlos.pk)
        self.assertEqual((worker.name, worker.profession), ('Carlos R.', 'PLUMBER'))
        self.assertEqual((worker.rating, worker.hourly_rate, worker.years, worker.distance_km), (4.8, 45_000.0, 12, None))
        # It goes to the provider of the model.
        self.assertEqual(worker.bio, 'Destapo sanitarios. Mi celular es [teléfono]')

    def test_a_zero_is_not_a_figure(self):
        """It is what a profile has before its first review, or without its years of experience."""
        nuevo = make_worker('Nuevo', average_rating=0, years_experience=0)
        worker = self.toolbox.workers([nuevo.pk])[nuevo.pk]
        self.assertEqual((worker.rating, worker.years), (None, None))

    def test_only_who_can_be_hired(self):
        """The four could be found: the engine learnt from them, and they changed afterwards."""
        workers = [make_worker(name) for name in ('Tarifa', 'Verificación', 'Cuenta')]
        own = make_worker('Pedro')
        self.assertEqual(len(self.toolbox.search('sanitario tapado')), RESULTS)
        without_rate, not_verified, closed = workers
        WorkerProfile.objects.filter(pk=without_rate.pk).update(hourly_rate=None)
        WorkerProfile.objects.filter(pk=not_verified.pk).update(is_verified=False)
        closed.user.is_active = False
        closed.user.save()
        # Nobody can send an order to themself.
        self.toolbox = DatabaseToolbox(own.user)
        self.assertCountEqual(self.search('sanitario tapado'), ['Carlos', 'Marta'])

    def test_who_cannot_be_hired_takes_nobodys_place(self):
        """Five without a rate go before Marta, who has a lower rating."""
        for number in range(RESULTS):
            make_worker(f'Nadie{number}', hourly_rate=None)
        self.assertEqual(self.search('sanitario tapado'), ['Carlos', 'Marta'])

    def test_with_a_trade_everybody_in_it_takes_part(self):
        """As in the world of the tests: the model knows that a roof is a mason's, and Iván does not say it."""
        self.assertEqual(self.search('se cayó un pedazo de arriba', oficio='MASON'), ['Iván'])
        self.assertEqual(self.search('se cayó un pedazo de arriba'), [])

    def test_in_other_the_words_decide(self):
        self.assertEqual(self.search('cambiar la cerradura', oficio='OTHER'), ['Rosa'])

    def test_a_zone_gives_distances_and_leaves_nobody_out(self):
        distances = {worker.first_name: worker.distance_km for worker in self.toolbox.search('sanitario', zona='gaira')}
        self.assertCountEqual(distances, ['Carlos', 'Marta'])
        self.assertLess(distances['Carlos'], 0.7)  # in Gaira: the distance is to the area of the worker
        self.assertGreater(distances['Marta'], 5)

    def test_a_minimum_rating(self):
        self.assertEqual(self.search('sanitario tapado', calificacion_minima=4.5), ['Carlos'])

    def test_with_nobody_to_search_among(self):
        WorkerProfile.objects.update(is_verified=False)
        self.assertEqual(self.search('sanitario tapado'), [])

    def test_reviews_are_the_newest_ones_and_without_personal_data(self):
        for number in range(REVIEWS + 1):
            make_review(self.carlos, self.ana, f'Trabajo número {number}, muy puntual', rating=4)
        make_review(self.carlos, self.ana, 'Escríbanle a carlos@example.com, cumple')
        make_review(self.marta, self.ana, 'Dejó todo sucio')
        reviews = self.toolbox.reviews(self.carlos.pk)
        self.assertEqual(len(reviews), REVIEWS)
        self.assertEqual(reviews[0], Review(5, 'Escríbanle a [correo], cumple'))
        self.assertEqual(reviews[1], Review(4, f'Trabajo número {REVIEWS}, muy puntual'))

    def test_workers_as_they_are_now(self):
        self.carlos.user.is_active = False
        self.carlos.user.save()
        gone = self.marta.pk
        self.marta.user.delete()
        workers = self.toolbox.workers([self.carlos.pk, gone, self.ivan.pk])
        self.assertEqual({key: worker.can_take_orders for key, worker in workers.items()}, {
            self.carlos.pk: False, self.ivan.pk: True,
        })

    def test_it_only_reads(self):
        make_review(self.carlos, self.ana, 'Muy puntual y ordenado')
        orders = ServiceOrder.objects.count()
        self.toolbox.search('sanitario tapado', zona='gaira')
        self.toolbox.reviews(self.carlos.pk)
        self.assertEqual((ServiceOrder.objects.count(), RecommendationLog.objects.count()), (orders, 0))
