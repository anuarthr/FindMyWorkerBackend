"""
Tests: el perfil de trabajador es solo para cuentas WORKER.

Cubre:
- /api/workers/me/ responde 403 a otros roles y no les crea un perfil
- Un trabajador sí lee, edita y recupera su perfil
- Perfiles creados por error para otros roles no salen en el catálogo, en la
  lista de pendientes del admin, en la búsqueda IA ni en las estadísticas
"""
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework import status
from rest_framework.test import APITestCase

from users.models import WorkerProfile
from users.services import RecommendationEngine
from users.services.dashboard_service import DashboardService

User = get_user_model()

ME_URL = '/api/workers/me/'


class WorkerProfileAccessTests(APITestCase):

    def setUp(self):
        cache.clear()
        self.client_user = User.objects.create_user(
            email='cliente@test.com', password='ClaveSegura123', role='CLIENT'
        )
        self.worker_user = User.objects.create_user(
            email='worker@test.com', password='ClaveSegura123', role='WORKER'
        )

    def test_client_gets_403_and_no_profile(self):
        self.client.force_authenticate(user=self.client_user)

        get_response = self.client.get(ME_URL)
        patch_response = self.client.patch(ME_URL, {'bio': 'No soy trabajador'}, format='json')

        self.assertEqual(get_response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(patch_response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(WorkerProfile.objects.filter(user=self.client_user).exists())

    def test_worker_reads_and_updates_profile(self):
        self.client.force_authenticate(user=self.worker_user)

        get_response = self.client.get(ME_URL)
        patch_response = self.client.patch(
            ME_URL, {'bio': 'Plomero con experiencia en fugas'}, format='json'
        )

        self.assertEqual(get_response.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            WorkerProfile.objects.get(user=self.worker_user).bio,
            'Plomero con experiencia en fugas',
        )

    def test_worker_without_profile_gets_one(self):
        WorkerProfile.objects.filter(user=self.worker_user).delete()
        self.client.force_authenticate(user=self.worker_user)

        response = self.client.get(ME_URL)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(WorkerProfile.objects.filter(user=self.worker_user).exists())


class StrayProfileVisibilityTests(APITestCase):
    """Un perfil de trabajador de una cuenta CLIENT (creado antes del arreglo)"""

    def setUp(self):
        cache.clear()
        self.viewer = User.objects.create_user(
            email='viewer@test.com', password='ClaveSegura123', role='CLIENT'
        )
        self.admin = User.objects.create_user(
            email='staff@test.com', password='ClaveSegura123', is_staff=True
        )
        self.worker_user = User.objects.create_user(
            email='worker@test.com', password='ClaveSegura123', role='WORKER'
        )
        self.worker_profile = WorkerProfile.objects.get(user=self.worker_user)
        self.worker_profile.profession = 'PLUMBER'
        self.worker_profile.bio = 'Plomero especialista en fugas de agua y tuberías'
        self.worker_profile.is_verified = True
        self.worker_profile.save()

        client_with_profile = User.objects.create_user(
            email='cliente@test.com', password='ClaveSegura123', role='CLIENT'
        )
        self.stray_profile = WorkerProfile.objects.create(
            user=client_with_profile,
            profession='ELECTRICIAN',
            bio='Plomero especialista en fugas de agua y tuberías',
            is_verified=True,
        )

    def test_catalog_hides_stray_profiles(self):
        self.client.force_authenticate(user=self.viewer)

        list_response = self.client.get('/api/workers/')
        detail_response = self.client.get(f'/api/workers/{self.stray_profile.id}/')

        ids = [worker['id'] for worker in list_response.data['results']]
        self.assertIn(self.worker_profile.id, ids)
        self.assertNotIn(self.stray_profile.id, ids)
        self.assertEqual(detail_response.status_code, status.HTTP_404_NOT_FOUND)

    def test_admin_pending_list_hides_stray_profiles(self):
        WorkerProfile.objects.filter(pk=self.stray_profile.pk).update(is_verified=False)
        self.client.force_authenticate(user=self.admin)

        response = self.client.get('/api/admin/workers/pending/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotIn(self.stray_profile.id, [worker['id'] for worker in response.data])

    def test_recommendations_skip_stray_profiles(self):
        engine = RecommendationEngine()
        engine.invalidate_cache()

        filtered = engine._apply_filters(WorkerProfile.objects.all(), {})
        results = engine.get_recommendations('plomero fuga de agua', strategy='tfidf', top_n=5)

        self.assertNotIn(self.stray_profile, filtered)
        self.assertNotIn(self.stray_profile.id, [r['worker'].id for r in results])

    def test_dashboard_profession_stats_skip_stray_profiles(self):
        stats = DashboardService._get_profession_statistics()

        self.assertNotIn('ELECTRICIAN', [row['profession'] for row in stats])
