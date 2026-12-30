"""
La tabla «Rutas» de docs/FRONTEND_API_SPEC.md dice lo mismo que el código.

Una ruta nueva, una que desaparece, un método que cambia o una que deja de ser solo de
administradores hacen fallar esta prueba hasta que la tabla lo diga.
"""
import re
from uuid import UUID

from django.contrib.auth.models import AnonymousUser
from django.test import SimpleTestCase
from django.urls import resolve
from rest_framework.permissions import IsAdminUser
from rest_framework.schemas.generators import EndpointEnumerator

from core.test_rate_limits_doc import GUIDE, views

WITH_UUID = {'conversation_id', 'log_id'}  # en los demás huecos de una ruta va un número


def routes_in_the_guide():
    """Las filas de la tabla: [(ruta, métodos, quién), ...]"""
    section = GUIDE.read_text(encoding='utf-8').split('\n## Rutas\n')[1].split('\n## ')[0]
    rows = [line.strip('|').split('|') for line in section.splitlines() if line.startswith('|')]
    # Sin la cabecera ni la línea de guiones.
    return [(path.strip(' `'), set(methods.strip().split(', ')), who.strip()) for path, methods, _, who, _ in rows[2:]]


def answered(path):
    """Los métodos de la vista que contesta: si dos rutas casan, la primera."""
    example = re.sub(r'{(\w+)}', lambda gap: str(UUID(int=0)) if gap[1] in WITH_UUID else '1', path)
    return set(EndpointEnumerator().get_allowed_methods(resolve(example).func))


class ApiIndexDocTests(SimpleTestCase):

    def setUp(self):
        self.rows = routes_in_the_guide()

    def test_every_route_has_its_row_and_its_methods(self):
        code = {path: answered(path) for path in {endpoint.split()[1] for endpoint, _ in views()}}
        self.assertEqual({path: methods for path, methods, _ in self.rows}, code)
        self.assertEqual(len(self.rows), len(code), 'Hay una ruta en dos filas.')

    def test_who_can_call_each_one(self):
        who = {path: text for path, _, text in self.rows}
        for endpoint, view in views():
            method, path = endpoint.split()
            permissions = view.get_permissions()
            with self.subTest(endpoint=endpoint):
                only_admins = any(isinstance(permission, IsAdminUser) for permission in permissions)
                self.assertEqual(who[path] == 'administrador', only_admins)
                if who[path] == 'cualquiera':
                    view.request.user = AnonymousUser()
                    self.assertTrue(all(permission.has_permission(view.request, view) for permission in permissions))
