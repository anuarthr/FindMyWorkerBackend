"""
El correo, el teléfono y la dirección de un trabajador solo los reciben su dueño y los
administradores.
"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APITestCase

from users.models import WorkerProfile


class PublicContactDataTests(APITestCase):

    CONTACT = {
        'email': 'contacto.privado@test.com',
        'phone_number': '+57 300 555 0199',
        'address': 'Calle privada 12',
        'postal_code': '470099',
    }
    PUBLIC_FIELDS = {
        'id', 'first_name', 'last_name', 'role', 'avatar', 'city', 'state', 'country', 'is_demo',
    }

    def setUp(self):
        cache.clear()  # el modelo y los límites de peticiones de otras pruebas
        self.addCleanup(cache.clear)
        self.worker = self.account(role='WORKER', first_name='Inés', city='Santa Marta', **self.CONTACT)
        self.profile = WorkerProfile.objects.get(user=self.worker)
        WorkerProfile.objects.filter(pk=self.profile.pk).update(
            profession='PLUMBER', bio='Destapo lavaplatos y cambio sifones.',
            average_rating=Decimal('4.6'), is_verified=True,
        )
        self.reviews = reverse('worker-reviews', args=[self.profile.pk])

    @staticmethod
    def account(email='otra@test.com', **fields):
        return get_user_model().objects.create_user(email=email, password=None, **fields)

    def assertNoContact(self, response):
        self.assertEqual(response.status_code, 200, response.content)
        body = response.content.decode()
        for field, value in self.CONTACT.items():
            self.assertNotIn(value, body, field)

    def test_strangers_do_not_get_it(self):
        search = {'query': 'lavaplatos', 'language': 'es', 'strategy': 'hybrid', 'top_n': 5}
        for role in ('CLIENT', 'WORKER'):
            self.client.force_authenticate(self.account(email=f'{role}@test.com', role=role))
            found = {
                'la lista': self.client.get('/api/workers/', {'profession': 'PLUMBER'}),
                'la ficha': self.client.get(f'/api/workers/{self.profile.pk}/'),
                'la búsqueda': self.client.post(reverse('worker-recommend'), search, format='json'),
                'las reseñas': self.client.get(self.reviews),
            }
            for name, response in found.items():
                with self.subTest(name, role=role):
                    self.assertNoContact(response)
            for user in (
                found['la lista'].data['results'][0]['user'],
                found['la ficha'].data['user'],
                found['la búsqueda'].data['recommendations'][0]['user'],
            ):
                self.assertEqual(user['first_name'], 'Inés')
                self.assertEqual(set(user), self.PUBLIC_FIELDS)

    def test_somebody_without_a_name_is_not_called_by_their_email(self):
        get_user_model().objects.filter(pk=self.worker.pk).update(first_name='', last_name='')
        self.client.force_authenticate(self.account(role='CLIENT'))
        for url in (f'/api/workers/{self.profile.pk}/', self.reviews):
            with self.subTest(url):
                self.assertNoContact(self.client.get(url))

    def test_the_owner_and_who_approves_the_profile_still_get_it(self):
        WorkerProfile.objects.filter(pk=self.profile.pk).update(is_verified=False)
        admin = self.account(email='admin@test.com', is_staff=True)
        for user, url, profile in (
            (self.worker, '/api/workers/me/', lambda data: data),
            (admin, '/api/admin/workers/pending/', lambda data: data[0]),
            (admin, f'/api/admin/workers/{self.profile.pk}/', lambda data: data),
        ):
            with self.subTest(url):
                self.client.force_authenticate(user)
                shown = profile(self.client.get(url).data)['user']
                self.assertEqual({field: shown[field] for field in self.CONTACT}, self.CONTACT)
