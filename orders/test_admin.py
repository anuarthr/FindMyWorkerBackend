"""
Tests del admin de Django para las reseñas.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class ReviewAdminTests(TestCase):

    def test_a_review_cannot_be_added_from_the_admin(self):
        """La escribe el cliente de la orden. Antes el botón llevaba a un error 500"""
        admin = get_user_model().objects.create_superuser(email='admin@test.com', password=None)
        self.client.force_login(admin)
        add_url = reverse('admin:orders_review_add')

        self.assertNotContains(self.client.get(reverse('admin:orders_review_changelist')), add_url)
        self.assertEqual(self.client.get(add_url).status_code, 403)
