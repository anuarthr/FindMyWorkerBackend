"""
Una persona no puede salir con dos porcentajes de coincidencia para las mismas palabras.

La lista del inicio del cliente (ClientHome.jsx) y el buscador (SearchWorkers.jsx) pintan la
misma tarjeta, que enseña recommendation_score si la respuesta lo trae. Aquí se piden las dos
listas como las pide la web.
"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APITestCase

from users.models import WorkerProfile


class OneMatchPercentageTests(APITestCase):

    WORDS = 'lavaplatos'
    # Lo que manda el inicio si el navegador no da la ubicación (DEFAULT_LOCATION).
    HOME = {'lat': 11.24079, 'lng': -74.19904, 'radius': 50}

    def setUp(self):
        cache.clear()  # el modelo y los límites de peticiones de otras pruebas
        self.addCleanup(cache.clear)
        self.plumber = self.worker('PLUMBER', 'Destapo lavaplatos y cambio sifones.', '4.6', 11.2404)
        self.carpenter = self.worker('CARPENTER', 'Hago cocinas y ajusto el mueble del lavaplatos.', '4.9', 11.2500)
        self.worker('ELECTRICIAN', 'Cambio breakers y tableros viejos.', '4.2', 11.2404)
        viewer = get_user_model().objects.create_user(email='cliente@test.com', password=None, role='CLIENT')
        self.client.force_authenticate(user=viewer)

    def worker(self, profession, bio, rating, latitude):
        user = get_user_model().objects.create_user(
            email=f'{profession.lower()}@test.com', password=None, role='WORKER',
        )
        profile, _ = WorkerProfile.objects.update_or_create(user=user, defaults={
            'profession': profession, 'bio': bio, 'average_rating': Decimal(rating),
            'is_verified': True, 'location': Point(-74.1990, latitude, srid=4326),
        })
        return profile

    def home(self):
        """getWorkers, src/api/workers.js: el inicio manda una ubicación sin que nadie la elija."""
        response = self.client.get(
            '/api/workers/', {'search': self.WORDS, 'ordering': '-average_rating', **self.HOME},
        )
        return {row['id']: row.get('recommendation_score') for row in response.data['results']}

    def search(self, location):
        """searchWorkers, src/api/recommendations.js: la ubicación, solo si el cliente la elige."""
        response = self.client.post(reverse('worker-recommend'), {
            'query': self.WORDS, 'language': 'es', 'strategy': 'hybrid', 'top_n': 10, **location,
        }, format='json')
        return {row['id']: row['recommendation_score'] for row in response.data['recommendations']}

    def test_the_home_never_contradicts_the_search(self):
        home = self.home()
        for name, location in {
            'sin ubicación en el buscador': {},
            'con la del inicio': {
                'latitude': self.HOME['lat'], 'longitude': self.HOME['lng'], 'max_distance_km': self.HOME['radius'],
            },
            'con otra, elegida en el mapa': {'latitude': 11.2100, 'longitude': -74.1700, 'max_distance_km': 20},
        }.items():
            with self.subTest(name):
                search = self.search(location)
                # Los dos salen en las dos pantallas, y el buscador da un número a cada uno.
                self.assertCountEqual(home, [self.plumber.pk, self.carpenter.pk])
                self.assertTrue(all(search.get(pk) for pk in home), search)
                # El inicio puede no dar ninguno; si lo da, tiene que ser el del buscador.
                shown = {pk: score for pk, score in home.items() if score is not None}
                self.assertEqual(shown, {pk: search[pk] for pk in shown})
