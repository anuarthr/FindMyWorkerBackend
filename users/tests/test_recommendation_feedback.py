"""
Clics y contrataciones sobre los resultados de una búsqueda.

Cubre:
    - POST /api/users/workers/recommend/<log_id>/click/
    - El campo opcional recommendation_log_id de POST /api/orders/
    - Que el endpoint de analytics cuente esos clics y contrataciones
    - El recorrido completo con el buscador real

Necesitan PostGIS (WorkerProfile tiene un PointField).
"""
import uuid
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from users.models import RecommendationLog, WorkerProfile
from users.services import RecommendationEngine

User = get_user_model()

FEEDBACK_LOGGER = 'users.services.recommendation_feedback'


def make_worker(email, profession, bio):
    """Trabajador verificado y con tarifa, para que se le pueda crear una orden."""
    user = User.objects.create_user(email=email, password='test123', role='WORKER')
    # El perfil ya existe (señal post_save de WORKER); lo actualizamos.
    profile, _ = WorkerProfile.objects.update_or_create(
        user=user,
        defaults=dict(
            is_verified=True,
            profession=profession,
            bio=bio,
            hourly_rate=Decimal('30000.00'),
            average_rating=Decimal('4.5'),
            location=Point(-74.2110, 11.2403, srid=4326),
        ),
    )
    return profile


class FeedbackTestCase(TestCase):
    """Dos clientes, tres trabajadores en los resultados, uno fuera y una búsqueda del cliente."""

    def setUp(self):
        self.client = APIClient()
        self.client_user = User.objects.create_user(
            email='cliente@test.com', password='test123', role='CLIENT'
        )
        self.other_client = User.objects.create_user(
            email='otro@test.com', password='test123', role='CLIENT'
        )
        self.workers = [
            make_worker('plomero@test.com', 'PLUMBER', 'Plomero para fugas y tuberías'),
            make_worker('electricista@test.com', 'ELECTRICIAN', 'Electricista para instalaciones'),
            make_worker('pintor@test.com', 'PAINTER', 'Pintor de interiores y fachadas'),
        ]
        self.outsider = make_worker('carpintero@test.com', 'CARPENTER', 'Carpintero de muebles a medida')
        self.log = self.make_log(user=self.client_user)

    def make_log(self, user):
        """Búsqueda guardada con los tres trabajadores en orden."""
        return RecommendationLog.objects.create(
            query='necesito un plomero',
            processed_query='necesit plomer',
            strategy_used='tfidf',
            user=user,
            results_count=len(self.workers),
            top_worker_ids=[str(worker.pk) for worker in self.workers],
        )

    def click(self, worker, log=None):
        url = reverse('worker-recommend-click', args=[(log or self.log).pk])
        return self.client.post(url, {'worker_id': worker.pk}, format='json')

    def order(self, worker, user=None, **extra):
        """Crea una orden como lo hace el modal de contratación."""
        self.client.force_authenticate(user=user or self.client_user)
        data = {'worker': worker.pk, 'description': 'Arreglar una fuga en el baño', **extra}
        return self.client.post(reverse('order-create'), data, format='json')


class RecommendationClickTests(FeedbackTestCase):

    def test_a_click_stores_the_worker_and_its_position(self):
        self.client.force_authenticate(user=self.client_user)

        response = self.click(self.workers[1])

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {
            'log_id': str(self.log.pk),
            'worker_clicked': self.workers[1].pk,
            'click_position': 1,
        })
        self.log.refresh_from_db()
        self.assertEqual(self.log.worker_clicked, self.workers[1])
        self.assertEqual(self.log.click_position, 1)

    def test_the_search_keeps_its_best_ranked_click(self):
        self.client.force_authenticate(user=self.client_user)

        self.click(self.workers[2])
        self.click(self.workers[0])
        response = self.click(self.workers[1])

        # El segundo resultado no mejora el primero: la búsqueda se queda con él.
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['worker_clicked'], self.workers[0].pk)
        self.assertEqual(response.data['click_position'], 0)
        self.log.refresh_from_db()
        self.assertEqual(self.log.reciprocal_rank, 1.0)

    def test_a_worker_outside_the_results_is_rejected(self):
        self.client.force_authenticate(user=self.client_user)

        response = self.click(self.outsider)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('worker_id', response.data)
        self.log.refresh_from_db()
        self.assertIsNone(self.log.worker_clicked)
        self.assertIsNone(self.log.click_position)

    def test_a_worker_deleted_after_the_search_is_rejected(self):
        self.client.force_authenticate(user=self.client_user)
        worker = self.workers[1]
        worker.user.delete()

        response = self.click(worker)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.log.refresh_from_db()
        self.assertIsNone(self.log.click_position)

    def test_a_search_of_another_user_is_not_found(self):
        self.client.force_authenticate(user=self.other_client)

        response = self.click(self.workers[0])

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.log.refresh_from_db()
        self.assertIsNone(self.log.worker_clicked)

    def test_without_a_session_a_users_search_is_not_found(self):
        response = self.click(self.workers[0])

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_an_anonymous_search_takes_clicks_without_a_session(self):
        log = self.make_log(user=None)

        response = self.click(self.workers[2], log=log)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['click_position'], 2)

    def test_an_unknown_search_is_not_found(self):
        self.client.force_authenticate(user=self.client_user)
        url = reverse('worker-recommend-click', args=[uuid.uuid4()])

        response = self.client.post(url, {'worker_id': self.workers[0].pk}, format='json')

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_the_worker_id_is_required(self):
        self.client.force_authenticate(user=self.client_user)
        url = reverse('worker-recommend-click', args=[self.log.pk])

        for body in ({}, {'worker_id': 'abc'}, {'worker_id': 0}):
            with self.subTest(body=body):
                response = self.client.post(url, body, format='json')
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class RecommendationHireTests(FeedbackTestCase):

    def test_an_order_from_a_search_counts_as_a_hire(self):
        response = self.order(self.workers[1], recommendation_log_id=str(self.log.pk))

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertNotIn('recommendation_log_id', response.data)
        self.log.refresh_from_db()
        self.assertEqual(self.log.worker_hired, self.workers[1])
        # Llegar al trabajador desde los resultados también es un clic en él.
        self.assertEqual(self.log.worker_clicked, self.workers[1])
        self.assertEqual(self.log.click_position, 1)

    def test_the_hire_keeps_a_better_click(self):
        self.client.force_authenticate(user=self.client_user)
        self.click(self.workers[0])

        self.order(self.workers[2], recommendation_log_id=str(self.log.pk))

        self.log.refresh_from_db()
        self.assertEqual(self.log.worker_hired, self.workers[2])
        self.assertEqual(self.log.worker_clicked, self.workers[0])
        self.assertEqual(self.log.click_position, 0)

    def test_only_the_first_hire_of_a_search_counts(self):
        self.order(self.workers[1], recommendation_log_id=str(self.log.pk))

        response = self.order(self.workers[2], recommendation_log_id=str(self.log.pk))

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.log.refresh_from_db()
        self.assertEqual(self.log.worker_hired, self.workers[1])

    def test_orders_that_cannot_count_are_created_anyway(self):
        other_log = self.make_log(user=self.other_client)
        cases = {
            'search of another client': (self.workers[0], str(other_log.pk)),
            'worker outside the results': (self.outsider, str(self.log.pk)),
            'malformed id': (self.workers[0], 'no-es-un-uuid'),
            'unknown search': (self.workers[0], str(uuid.uuid4())),
        }

        for name, (worker, log_id) in cases.items():
            with self.subTest(name), self.assertLogs(FEEDBACK_LOGGER, level='WARNING'):
                response = self.order(worker, recommendation_log_id=log_id)
                self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        for log in (self.log, other_log):
            log.refresh_from_db()
            self.assertIsNone(log.worker_hired)
            self.assertIsNone(log.worker_clicked)

    def test_an_order_without_a_search_leaves_the_logs_alone(self):
        for extra in ({}, {'recommendation_log_id': ''}, {'recommendation_log_id': None}):
            with self.subTest(extra=extra):
                response = self.order(self.workers[0], **extra)
                self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        self.log.refresh_from_db()
        self.assertIsNone(self.log.worker_hired)
        self.assertIsNone(self.log.worker_clicked)


class FeedbackAnalyticsTests(FeedbackTestCase):

    def test_the_analytics_count_the_clicks_and_hires(self):
        admin = User.objects.create_user(
            email='admin@test.com', password='admin123', role='ADMIN', is_staff=True
        )
        logs = [self.log] + [self.make_log(user=self.client_user) for _ in range(3)]
        self.client.force_authenticate(user=self.client_user)
        self.click(self.workers[0], log=logs[0])
        self.click(self.workers[1], log=logs[1])
        self.order(self.workers[1], recommendation_log_id=str(logs[1].pk))

        self.client.force_authenticate(user=admin)
        response = self.client.get(reverse('recommendation-analytics'), {'days': 1})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['total_queries'], 4)
        self.assertEqual(response.data['avg_ctr'], 0.5)
        self.assertEqual(response.data['avg_conversion_rate'], 0.25)
        # Media de 1/(posición + 1) entre las búsquedas con clic: (1/1 + 1/2) / 2.
        self.assertEqual(response.data['avg_mrr'], 0.75)
        self.assertEqual(response.data['ab_test_results']['tfidf']['avg_ctr'], 0.5)


class SearchClickHireFlowTests(FeedbackTestCase):
    """El recorrido completo con el buscador real: buscar, abrir un resultado y contratarlo."""

    def setUp(self):
        super().setUp()
        RecommendationEngine().train_model(force_retrain=True)

    def tearDown(self):
        RecommendationEngine().invalidate_cache()
        super().tearDown()

    def test_search_click_and_hire(self):
        self.client.force_authenticate(user=self.client_user)
        response = self.client.post(
            reverse('worker-recommend'),
            {'query': 'plomero para una fuga', 'strategy': 'tfidf', 'top_n': 3},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        log_id = response.data['log_id']
        first = response.data['recommendations'][0]
        self.assertEqual(first['id'], self.workers[0].pk)

        response = self.client.post(
            reverse('worker-recommend-click', args=[log_id]),
            {'worker_id': first['id']},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['click_position'], 0)

        response = self.order(self.workers[0], recommendation_log_id=log_id)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        log = RecommendationLog.objects.get(pk=log_id)
        self.assertEqual(log.user, self.client_user)
        self.assertEqual(log.worker_clicked, self.workers[0])
        self.assertEqual(log.click_position, 0)
        self.assertEqual(log.worker_hired, self.workers[0])
