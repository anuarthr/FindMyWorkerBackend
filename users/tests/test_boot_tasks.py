"""
Tests de boot_tasks, el comando que corre en un solo proceso los pasos opcionales
del arranque (entrypoint.sh).

Cubre:
- Corre los pasos en el orden de antes, con opciones que existen en cada comando
- Sin DJANGO_SUPERUSER_EMAIL no intenta crear el superusuario
- Solo con CLEAN_STORED_PHOTOS limpia las fotos ya guardadas, y es el último paso
- Un paso que falla, o que llama a sys.exit, deja un WARN y los siguientes corren igual
- La traza de un fallo va al log sin el correo que traiga
- Un paso que se pasa de su límite se corta aunque capture Exception, los siguientes
  corren igual y el temporizador queda apagado
- La salida de un paso de verdad (check_s3, sin base) llega al log del comando
- Con los comandos de verdad y la base de pruebas: el primer arranque siembra la demo y
  crea el superusuario, y en el segundo el superusuario repetido solo deja un aviso
- Ni migrate ni boot_tasks cargan scikit-learn (en otro proceso, sin base)
"""
import os
import signal
import subprocess
import sys
import time
import unittest
from io import StringIO
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError
from django.test import SimpleTestCase, TestCase, override_settings

from users.management.commands import boot_tasks
from users.management.commands.seed_demo import DEMO_CLIENT_EMAIL, WORKERS

User = get_user_model()

ALL_STEPS = [
    'check_s3', 'createsuperuser', 'seed_demo', 'load_knowledge', 'flushexpiredtokens', 'purge_agent_conversations',
    'purge_ai_traces',
]
# Con CLEAN_STORED_PHOTOS, además.
CLEAN_PHOTOS = 'clean_stored_photos'

# Media en memoria: check_s3 y seed_demo no salen a la red ni escriben en disco.
IN_MEMORY_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}


def _environ(**values):
    """os.environ con estos valores; None quita la variable."""
    environ = {key: value for key, value in os.environ.items() if key not in values}
    environ.update({key: value for key, value in values.items() if value is not None})
    return environ


class BootTasksTests(SimpleTestCase):
    """boot_tasks con los pasos simulados, sin base"""

    def _boot(self, effects=None, **env):
        """Corre boot_tasks. effects: nombre del paso -> función que hace de paso."""
        calls = []

        def fake_call_command(name, **options):
            calls.append(name)
            if effects and name in effects:
                effects[name]()

        values = {
            'DJANGO_SUPERUSER_EMAIL': 'admin@example.invalid', 'SEED_DEMO_RESET': '', 'CLEAN_STORED_PHOTOS': None,
        }
        values.update(env)
        out, err = StringIO(), StringIO()
        with patch.dict(os.environ, _environ(**values), clear=True), \
                patch.object(boot_tasks, 'call_command', side_effect=fake_call_command):
            call_command('boot_tasks', stdout=out, stderr=err)
        return calls, out.getvalue(), err.getvalue()

    def test_runs_the_steps_in_order(self):
        """Los siete pasos, en su orden y cada uno con su cabecera"""
        calls, out, _err = self._boot()

        self.assertEqual(calls, ALL_STEPS)
        headers = [line for line in out.splitlines() if line.startswith('==> ')]
        self.assertEqual(headers, [
            '==> Checking media storage (best-effort)',
            '==> Creating superuser (best-effort)',
            '==> Seeding demo data (best-effort)',
            '==> Loading the knowledge base (best-effort)',
            '==> Flushing expired refresh tokens (best-effort)',
            '==> Deleting old conversations with the agent (best-effort)',
            '==> Deleting old traces of the AI (best-effort)',
        ])
        self.assertNotIn('WARN', out)

    def test_the_options_exist_in_the_real_commands(self):
        """call_command valida las opciones contra los comandos de verdad, sin ejecutarlos"""
        executed = []

        def fake_execute(command, *args, **options):
            executed.append((command.__module__.rsplit('.', 1)[-1], options))

        env = _environ(
            DJANGO_SUPERUSER_EMAIL='admin@example.invalid',
            SEED_DEMO_RESET='2026-12-08',
            CLEAN_STORED_PHOTOS='2026-12-28',
        )
        with patch.dict(os.environ, env, clear=True), \
                patch.object(BaseCommand, 'execute', autospec=True, side_effect=fake_execute):
            boot_tasks.Command(stdout=StringIO(), stderr=StringIO()).handle()

        self.assertEqual([name for name, _options in executed], [*ALL_STEPS, CLEAN_PHOTOS])
        options = dict(executed)
        self.assertIs(options['createsuperuser']['interactive'], False)
        self.assertEqual(options['seed_demo']['reset_on'], '2026-12-08')
        self.assertEqual(options[CLEAN_PHOTOS]['rewrite_on'], '2026-12-28')
        self.assertIs(options[CLEAN_PHOTOS]['rewrite'], False)

    def test_skips_the_superuser_without_its_email(self):
        """Sin DJANGO_SUPERUSER_EMAIL no intenta crear el superusuario"""
        calls, out, _err = self._boot(DJANGO_SUPERUSER_EMAIL=None)

        self.assertEqual(calls, [step for step in ALL_STEPS if step != 'createsuperuser'])
        self.assertNotIn('superuser', out)

    def test_cleans_the_stored_photos_only_when_asked_and_last(self):
        """Con CLEAN_STORED_PHOTOS hay un paso más, detrás de todos; vacía es como no ponerla"""
        calls, out, _err = self._boot(CLEAN_STORED_PHOTOS='2026-12-28')

        self.assertEqual(calls, [*ALL_STEPS, CLEAN_PHOTOS])
        self.assertIn('==> Cleaning stored photos (best-effort)', out)

        calls, out, _err = self._boot(CLEAN_STORED_PHOTOS='')

        self.assertEqual(calls, ALL_STEPS)
        self.assertNotIn('photos', out)

    def test_a_failing_step_warns_and_the_next_ones_run(self):
        """Un paso que falla deja su error y un WARN, como cuando era su propio proceso"""
        def taken():
            raise CommandError('Error: That email is already taken.')

        calls, out, err = self._boot(effects={'createsuperuser': taken})

        self.assertEqual(calls, ALL_STEPS)
        self.assertIn('CommandError: Error: That email is already taken.', err)
        self.assertIn('WARN: superuser already exists or creation skipped', out)
        self.assertEqual(out.count('WARN'), 1)

    def test_an_unexpected_error_leaves_its_traceback(self):
        """Un error inesperado deja su traza en el log y no detiene el arranque"""
        def boom():
            raise RuntimeError('boom')

        calls, out, err = self._boot(effects={'seed_demo': boom})

        self.assertEqual(calls, ALL_STEPS)
        self.assertIn('Traceback', err)
        self.assertIn('RuntimeError: boom', err)
        self.assertIn('WARN: demo seed skipped', out)

    def test_a_traceback_does_not_carry_an_address(self):
        """La base cita el valor que se repite, y puede ser el correo de alguien"""
        def repeated():
            raise IntegrityError('DETAIL:  Key (email)=(ana@example.com) already exists.')

        _calls, _out, err = self._boot(effects={'createsuperuser': repeated})

        self.assertIn('IntegrityError: DETAIL:  Key (email)=([correo]) already exists.', err)
        self.assertNotIn('ana@', err)

    def test_a_step_that_exits_does_not_end_the_others(self):
        """Un sys.exit dentro de un paso no termina el proceso"""
        def leave():
            raise SystemExit(1)

        calls, out, _err = self._boot(effects={'check_s3': leave})

        self.assertEqual(calls, ALL_STEPS)
        self.assertIn(
            'WARN: media storage check failed, uploads or images may not work', out
        )

    @unittest.skipUnless(hasattr(signal, 'SIGALRM'), 'el límite por paso usa SIGALRM (Linux, como Render)')
    def test_a_step_that_runs_out_of_time_is_stopped(self):
        """Un paso colgado se corta en su límite aunque capture Exception, y siguen los demás"""
        def hang():
            try:
                time.sleep(30)
            except Exception:  # noqa: BLE001 - un paso que se lo traga todo
                pass

        handler_before = signal.getsignal(signal.SIGALRM)
        start = time.monotonic()
        with patch.object(boot_tasks, 'SEED_DEMO_SECONDS', 0.2):
            calls, out, _err = self._boot(effects={'seed_demo': hang})
        elapsed = time.monotonic() - start

        self.assertLess(elapsed, 5)
        self.assertEqual(calls, ALL_STEPS)
        self.assertIn('WARN: stopped after 0.2s: demo seed skipped', out)
        self.assertEqual(out.count('WARN'), 1)
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0.0, 0.0))
        self.assertEqual(signal.getsignal(signal.SIGALRM), handler_before)

    def test_limits_are_written_like_before(self):
        """Los límites salen en el log como los escribía entrypoint.sh"""
        self.assertEqual(
            [boot_tasks.limit_label(seconds) for seconds in (90, 60, 240, 0.2)],
            ['90s', '60s', '4m', '0.2s'],
        )

    @override_settings(USE_S3=False, STORAGES=IN_MEMORY_STORAGES)
    def test_a_real_step_writes_to_the_same_log(self):
        """La salida de un paso de verdad (check_s3, que no usa la base) llega al log del comando"""
        out, err = StringIO(), StringIO()
        command = boot_tasks.Command(stdout=out, stderr=err)

        command.run_step(command.steps()[0])

        self.assertIn('Storage is working', out.getvalue())
        self.assertNotIn('WARN', out.getvalue(), err.getvalue())


@override_settings(USE_S3=False, STORAGES=IN_MEMORY_STORAGES)
class BootTasksWithTheRealStepsTests(TestCase):
    """boot_tasks con los comandos de verdad, contra la base de pruebas"""

    ADMIN_EMAIL = 'boot-admin@example.invalid'

    def _boot(self):
        env = _environ(
            DJANGO_SUPERUSER_EMAIL=self.ADMIN_EMAIL,
            DJANGO_SUPERUSER_PASSWORD='clave-solo-para-esta-prueba',
            SEED_DEMO_RESET='',
        )
        out, err = StringIO(), StringIO()
        with patch.dict(os.environ, env, clear=True):
            call_command('boot_tasks', stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def test_a_first_boot_runs_every_step(self):
        """En una base nueva: el almacenamiento responde, se crea el superusuario y la demo"""
        out, err = self._boot()

        self.assertNotIn('WARN', out, err)
        self.assertIn('Storage is working', out)
        self.assertIn('Demo seed complete', out)
        self.assertIn('No embeddings provider', out)
        self.assertTrue(User.objects.filter(email=self.ADMIN_EMAIL, is_superuser=True).exists())
        self.assertTrue(User.objects.filter(email=DEMO_CLIENT_EMAIL).exists())
        self.assertEqual(
            User.objects.filter(email__in=[worker['email'] for worker in WORKERS]).count(),
            len(WORKERS),
        )

    def test_a_superuser_that_exists_only_warns(self):
        """En el segundo arranque el superusuario ya existe: un aviso y los demás pasos siguen"""
        self._boot()

        out, err = self._boot()

        self.assertIn('CommandError: Error: That email is already taken.', err)
        self.assertIn('WARN: superuser already exists or creation skipped', out)
        self.assertEqual(out.count('WARN'), 1)
        self.assertIn('Demo seed complete', out)
        self.assertIn('==> Deleting old conversations with the agent (best-effort)', out)


# Lo que carga un proceso de migrate o de boot_tasks antes de tocar la base: Django
# (con las señales de cada app), el módulo management de cada app, las migraciones y
# los comandos que recibe. Escribe qué paquetes pesados quedaron cargados.
BOOT_IMPORTS_SCRIPT = '''
import sys
from importlib import import_module

import django

django.setup()

from django.apps import apps
from django.core.management import get_commands, load_command_class
from django.db.migrations.loader import MigrationLoader
from django.utils.module_loading import module_has_submodule

for app_config in apps.get_app_configs():
    if module_has_submodule(app_config.module, 'management'):
        import_module('.management', app_config.name)
MigrationLoader(None, ignore_no_migrations=True)
commands = get_commands()
for name in sys.argv[1:]:
    load_command_class(commands[name], name)
print('PESADOS=' + ' '.join(m for m in ('sklearn', 'scipy', 'joblib') if m in sys.modules))
'''


class BootDoesNotLoadTheEngineTests(SimpleTestCase):
    """
    Ni migrate ni boot_tasks cargan el motor de recomendación (scikit-learn).

    Casi duplicaba lo que tardan en arrancar (CPU medida en local el 2026-12-09), y el
    plan gratuito de Render repite el arranque cada vez que el servicio despierta. Todo
    proceso de Django carga users.signals y, con él, users.services: un import del motor
    ahí, en un comando del arranque o en una migración lo trae de vuelta. Corre en otro
    proceso porque este ya cargó el motor.
    """

    def test_django_and_the_boot_commands_do_not_import_scikit_learn(self):
        result = subprocess.run(
            [sys.executable, '-c', BOOT_IMPORTS_SCRIPT, 'migrate', 'boot_tasks', *ALL_STEPS, CLEAN_PHOTOS],
            cwd=settings.BASE_DIR, capture_output=True, text=True, timeout=120,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        loaded = [line for line in result.stdout.splitlines() if line.startswith('PESADOS=')]
        self.assertEqual(
            loaded, ['PESADOS='],
            'migrate o boot_tasks cargarían el motor de recomendación. Para ver quién lo '
            'importa: python -X importtime manage.py boot_tasks --help',
        )
