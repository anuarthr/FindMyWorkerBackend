"""
La caja «Busca por nombre u oficio» del inicio del cliente (ClientHome.jsx), que pide
GET /api/workers/?search= con cada letra.

Ninguna biografía de estas pruebas nombra un oficio de la app: quien sale al buscar uno,
sale por su oficio y no porque lo haya escrito.
"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework import status
from rest_framework.test import APITestCase

from users.models import WorkerProfile

LIST_URL = '/api/workers/'


class WorkerListSearchTests(APITestCase):

    @classmethod
    def setUpTestData(cls):
        cls.viewer = get_user_model().objects.create_user(
            email='cliente@test.com', password=None, role='CLIENT',
        )
        cls.worker('Andrés', 'Peñaranda', 'PLUMBER', bio='Destapo lavaplatos y cambio tuberías rotas.')
        cls.worker('Julio', 'Rivas', 'PLUMBER', bio='Reviso calentadores a gas.')
        cls.worker('Lucía', 'Gómez', 'ELECTRICIAN', bio='Cambio breakers y enchufes quemados.')
        cls.worker('Óscar', 'Díaz', 'MASON', bio='Levanto muros y arreglo goteras.')
        cls.worker('Rosa', 'Maestre', 'PAINTER', bio='Dejo las paredes sin manchas.')
        cls.worker('Iván', 'Núñez', 'CARPENTER', bio='Fabrico clósets a la medida.')
        cls.worker('Marta', 'Solano', 'OTHER', bio='Cerrajería a domicilio.')
        cls.worker('Pedro', 'Vélez', 'OTHER', bio='Cuido jardines y patios.')

    @staticmethod
    def worker(first_name, last_name, profession, **fields):
        user = get_user_model().objects.create_user(
            email=f'worker{get_user_model().objects.count()}@test.com', password=None, role='WORKER',
            first_name=first_name, last_name=last_name,
        )
        WorkerProfile.objects.filter(user=user).update(profession=profession, **fields)

    def setUp(self):
        cache.clear()  # los límites de peticiones de otras pruebas
        self.addCleanup(cache.clear)
        self.client.force_authenticate(user=self.viewer)

    def search(self, words, **params):
        response = self.client.get(LIST_URL, {'search': words, **params})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.data

    def assertFinds(self, cases):
        for searches, first_names in cases.items():
            for words in searches:
                with self.subTest(search=words):
                    found = [worker['user']['first_name'] for worker in self.search(words)['results']]
                    self.assertCountEqual(found, first_names)

    def test_each_trade_by_its_name(self):
        self.assertFinds({
            ('plomero', 'Plomeros', 'plomeria', 'plom', 'plumbers', 'plumbing'): ['Andrés', 'Julio'],
            ('electricista', 'eléctrico', 'electrica', 'electricis', 'electricians', 'electrical'): ['Lucía'],
            ('albañil', 'albanil', 'albañiles', 'alban', 'maestro de obra', 'masons', 'bricklayer'): ['Óscar'],
            ('pintor', 'pintora', 'pintura', 'pint', 'painters', 'painting'): ['Rosa'],
            ('carpintero', 'carpinteria', 'carpin', 'carpenters', 'carpentry'): ['Iván'],
        })

    def test_people_by_first_and_last_name(self):
        self.assertFinds({
            ('Andrés', 'andres', 'Peñaranda', 'penar', 'Andrés Peñaranda', 'penaranda andres'): ['Andrés'],
            ('oscar',): ['Óscar'],
            ('maestre',): ['Rosa'],  # y no los maestros de obra
        })

    def test_words_of_a_bio_find_who_wrote_them(self):
        self.assertFinds({
            # Julio también es plomero, pero no lo dice.
            ('lavaplatos', 'tuberías', 'tuberias'): ['Andrés'],
            ('gas',): ['Julio'],
            # Marta y Pedro comparten oficio en la app: OTHER.
            ('cerrajeria',): ['Marta'],
            ('jardines',): ['Pedro'],
        })

    def test_every_word_narrows_the_list(self):
        self.assertFinds({
            ('plomero andres', 'un plomero peñaranda'): ['Andrés'],
            ('gomez electricista',): ['Lucía'],
            ('plomero rosa',): [],
        })

    def test_the_order_and_the_pages_stay_the_same(self):
        for number in range(12):
            self.worker(
                f'Persona {number}', 'Soto', 'PLUMBER',
                average_rating=Decimal(number * 7 % 12) / 4, is_verified=number % 3 == 0,
            )
        for params, order in (
            ({}, ('-is_verified', '-average_rating')),
            ({'ordering': '-average_rating'}, ('-average_rating',)),
        ):
            with self.subTest(params=params):
                expected = WorkerProfile.objects.filter(user__last_name='Soto').order_by(*order)
                pages = [self.search('plomero soto', page=page, **params) for page in (1, 2)]
                self.assertEqual([page['count'] for page in pages], [12, 12])
                self.assertEqual([len(page['results']) for page in pages], [10, 2])
                self.assertEqual(
                    [worker['id'] for page in pages for worker in page['results']],
                    [profile.id for profile in expected],
                )

    def test_ties_always_come_in_the_same_order(self):
        # Sin un desempate, la base puede devolver a los empatados distinto en cada página. Que
        # se note depende de cómo los tenga guardados, así que se mira el orden que se le pide.
        self.worker('Inés', 'Soto', 'PLUMBER', public_location=Point(-74.2, 11.24, srid=4326))
        for params in (
            {},
            {'ordering': '-average_rating', 'profession': 'PLUMBER'},
            {'ordering': 'no existe'},
            {'lat': 11.24, 'lng': -74.2, 'radius': 50},
        ):
            with self.subTest(params=params):
                with CaptureQueriesContext(connection) as sent:
                    self.client.get(LIST_URL, params)
                [page] = [query['sql'] for query in sent if 'ORDER BY' in query['sql']]
                self.assertIn('"users_workerprofile"."id" ASC LIMIT', page)

    def test_the_list_asks_for_a_session(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get(LIST_URL).status_code, status.HTTP_401_UNAUTHORIZED)
