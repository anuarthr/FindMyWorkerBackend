"""
Cada texto marcado para traducir tiene su inglés, y la API lo usa.

Un texto sin inglés no da ningún error: le llega en español a quien abre la web en inglés. Y Django
lee el .mo, no el .po: una traducción sin compilar tampoco se usa. El .mo va en el repositorio, porque
la imagen no lo compila. Cómo se añade un texto: docs/FRONTEND_API_SPEC.md, «Idioma de los mensajes».
"""
import ast
import re
from gettext import GNUTranslations
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from django.utils import timezone, translation
from rest_framework.test import APITestCase

from orders.models import Review, ServiceOrder, WorkHoursLog
from users.models import WorkerProfile

BASE = Path(settings.BASE_DIR)
ENGLISH = BASE / 'locale' / 'en' / 'LC_MESSAGES' / 'django.po'
GAPS = re.compile(r'%\(\w+\)\w|{\w+}')  # %(date)s y {distance}


def marked():
    """Los textos entre _() o cualquier gettext: [('orders/models.py:54', texto), ...]"""
    for package in BASE.glob('*/__init__.py'):
        for path in package.parent.rglob('*.py'):
            source = path.read_text(encoding='utf-8')
            if 'gettext' not in source:
                continue
            for node in ast.walk(ast.parse(source)):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, 'id', None) or getattr(node.func, 'attr', '')
                if name == '_' or 'gettext' in name:
                    # makemessages solo ve una cadena literal: ni f"..." ni una variable.
                    text = node.args[0].value if isinstance(node.args[0], ast.Constant) else ast.unparse(node)
                    yield f'{path.relative_to(BASE).as_posix()}:{node.lineno}', text


def written():
    """El .po: {texto: inglés}, sin las entradas vacías ni las dudosas (fuzzy), que no se compilan."""
    entries = {}
    for block in ENGLISH.read_text(encoding='utf-8').split('\n\n'):
        entry = {
            field: ''.join(ast.literal_eval(line) for line in lines.splitlines())
            for field, lines in re.findall(r'(?m)^(msgid|msgstr) ((?:".*"\n?)+)', block)
        }
        if entry.get('msgid') and entry['msgstr'] and not re.search(r'(?m)^#,.*\bfuzzy\b', block):
            entries[entry['msgid']] = entry['msgstr']
    return entries


def compiled():
    """Lo mismo, del .mo."""
    with ENGLISH.with_suffix('.mo').open('rb') as file:
        catalog = GNUTranslations(file)._catalog
    return {text: english for text, english in catalog.items() if text}  # sin la cabecera


class EnglishCatalogTests(SimpleTestCase):
    maxDiff = None

    def test_every_marked_text_has_its_english(self):
        english = written()
        self.assertEqual([(place, text) for place, text in marked() if text not in english], [])

    def test_the_mo_comes_from_the_po(self):
        self.assertEqual(compiled(), written())

    def test_the_english_has_the_same_gaps(self):
        """Un hueco con otro nombre es un KeyError al contestar, y solo en inglés"""
        for text, english in written().items():
            with self.subTest(text):
                self.assertCountEqual(GAPS.findall(english), GAPS.findall(text))


class EnglishAnswerTests(APITestCase):

    def test_the_errors_come_in_english(self):
        # Una petición deja su idioma puesto, y las pruebas que vienen detrás esperan el español.
        self.addCleanup(translation.activate, translation.get_language())
        self.client.credentials(HTTP_ACCEPT_LANGUAGE='en')
        customer, worker = (
            get_user_model().objects.create_user(email=f'{role}@test.com', password='password123', role=role)
            for role in ('CLIENT', 'WORKER')
        )
        without_hours, with_hours, reviewed = (
            ServiceOrder.objects.create(
                client=customer, worker=WorkerProfile.objects.get(user=worker), description='Pintar', status=status,
            )
            for status in ('IN_ESCROW', 'IN_ESCROW', 'COMPLETED')
        )
        approved = WorkHoursLog.objects.create(
            service_order=with_hours, date=timezone.localdate(), hours=2, approved_by_client=True,
        )
        review = {'rating': 5, 'comment': 'Quedó muy bien'}
        Review.objects.create(service_order=reviewed, **review)

        for user, method, path, data, expected in (
            (customer, 'patch', f'/api/orders/{without_hours.id}/status/', {'status': 'COMPLETED'}, {'status': [
                "The order can't be completed without approved hours. The agreed price must be more than $0.",
            ]}),
            (worker, 'delete', f'/api/orders/{with_hours.id}/work-hours/{approved.id}/', None, {
                'detail': 'These hours are already approved. Ask the client to revoke the approval so you can correct them.',
            }),
            (customer, 'post', f'/api/orders/{reviewed.id}/review/', review, {'non_field_errors': [
                'This order already has a review.',
            ]}),
            (customer, 'get', '/api/workers/me/', None, {
                'detail': 'Only worker accounts have a professional profile.',
            }),
        ):
            with self.subTest(path):
                self.client.force_authenticate(user)
                self.assertEqual(getattr(self.client, method)(path, data, format='json').json(), expected)
