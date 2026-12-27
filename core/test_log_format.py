"""
Tests del registro del servidor: una cuenta se nombra por su número, nunca por su correo.

Cubre:
- Ninguna línea del código lleva un correo al registro
- El correo que traiga una excepción sale tapado, y lo demás se lee igual
- Queda tapado cualquier correo con el que se puede tener una cuenta
- Un texto larguísimo no entretiene al servidor

Lo que escribe cada parte lo comprueban users/tests/test_logs.py, orders/test_logs.py y
orders/test_chat_consumer.py.
"""
import ast
import logging
import sys
import time
from pathlib import Path
from smtplib import SMTPRecipientsRefused

from django.conf import settings
from django.core.validators import validate_email
from django.test import SimpleTestCase

from core.log_format import without_emails


def _writes_in_the_log(call):
    """logger.info(...), logger.exception(...)"""
    owner = getattr(call.func, 'value', None)
    return isinstance(owner, ast.Name) and owner.id == 'logger'


def _reads_an_email(call):
    """user.email, client_email, data['email']"""
    for node in ast.walk(call):
        name = getattr(node, 'attr', None) or getattr(node, 'id', None) or ''
        if 'email' in name or getattr(node, 'value', None) == 'email':
            return True
    return False


class ServerLogTests(SimpleTestCase):

    def test_no_line_of_the_code_takes_an_email_to_the_log(self):
        """El formato lo taparía, pero [correo] no dice de quién es la línea: para eso está el número"""
        base = Path(settings.BASE_DIR)
        sources = [path for package in base.glob('*/__init__.py') for path in package.parent.rglob('*.py')]
        calls = [
            (path, node)
            for path in sources
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8')))
            if isinstance(node, ast.Call) and _writes_in_the_log(node)
        ]

        self.assertIn(base / 'orders' / 'consumers.py', {path for path, _ in calls})
        self.assertEqual(
            [f'{path.relative_to(base)}:{call.lineno}' for path, call in calls if _reads_an_email(call)], []
        )

    def test_an_exception_is_written_without_its_address(self):
        """En la consola y en el fichero, y sin perder lo que explica el fallo"""
        try:
            raise SMTPRecipientsRefused({'ana@example.com': (550, b'<ana@example.com>: no such user')})
        except SMTPRecipientsRefused:
            record = logging.makeLogRecord({'msg': 'No email for user %s', 'args': (7,), 'exc_info': sys.exc_info()})

        for name in settings.LOGGING['loggers']:
            handlers = logging.getLogger(name).handlers
            self.assertTrue(handlers, name)
            for handler in handlers:
                with self.subTest(logger=name, handler=handler.name):
                    written = handler.format(record)

                    self.assertIn('No email for user 7\nTraceback (most recent call last):', written)
                    self.assertIn("SMTPRecipientsRefused: {'[correo]': (550, b'<[correo]>: no such user')}", written)
                    self.assertNotIn('ana@', written)

    def test_any_address_that_can_have_an_account_is_covered(self):
        for address, written in (
            ('ana@example.com', '[correo]'),
            ('Ana.Ruiz+obras@correo.example.co', '[correo]'),
            ('ana_ruiz-2#casa@example.com', '[correo]'),
            ("ana'@example.com", '[correo]'),
            ('ana@españa.example', '[correo]'),
            ('ana@localhost', '[correo]'),
            ('ana@[192.0.2.1]', '[correo]]'),
            # Un apóstrofo también cierra una cadena: lo de antes se queda, y ya no es un correo.
            ("ana.o'higgins@example.com", "ana.o'[correo]"),
        ):
            with self.subTest(address):
                validate_email(address)  # así la comprueba el registro
                self.assertEqual(
                    without_emails(f'DETAIL:  Key (email)=({address}) already exists.'),
                    f'DETAIL:  Key (email)=({written}) already exists.',
                )

    def test_the_rest_of_the_text_stays(self):
        for mark in """ '"`<>()[]{}=,;:/?&|\\""":  # lo que rodea a un correo en una ruta, un JSON o una excepción
            with self.subTest(mark):
                self.assertEqual(
                    without_emails(f'uno{mark}ana@example.com{mark}dos'), f'uno{mark}[correo]{mark}dos'
                )
        for text in ('Order #12 created by user 5', '    @transaction.atomic', "    if '@' in value:"):
            with self.subTest(text):
                self.assertEqual(without_emails(text), text)

    def test_a_very_long_line_is_quick(self):
        """Un 404 escribe la ruta que se pidió, y la elige quien la pide"""
        start = time.perf_counter()
        without_emails('/' + 'a' * 30_000)

        self.assertLess(time.perf_counter() - start, 1)
