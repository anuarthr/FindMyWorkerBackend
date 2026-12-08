"""
Media (avatares y portafolio) en un bucket compatible con S3.

En producción la media va a Supabase Storage por su API compatible con S3 y los
estáticos se quedan en el contenedor con WhiteNoise, para que el arranque no dependa
del bucket. Supabase solo acepta claves en ASCII, así que los nombres de fichero
pierden las tildes antes de llegar al bucket. Ninguna prueba sale a la red: las
peticiones a S3 se construyen y se firman de verdad, pero un manejador de botocore
las intercepta antes de enviarlas, y la URL pública se lee con urlopen simulado.
"""
import importlib.util
import io
import os
import re
import urllib.error
import urllib.parse
from pathlib import Path
from unittest.mock import patch

from botocore.awsrequest import AWSResponse
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings
from django.utils.module_loading import import_string

ENDPOINT = 'https://abcdefghijklmnop.storage.supabase.co/storage/v1/s3'
PUBLIC_BASE = 'https://abcdefghijklmnop.supabase.co/storage/v1/object/public/findmyworker'

# Las claves que Supabase Storage acepta: VALID_OBJECT_KEY en src/storage/limits.ts de
# supabase/storage (commit 90955b8, leído el 2026-12-03). A cualquier otra le responde
# 400 Bad Request, también en el HeadObject con el que Django busca un nombre libre.
SUPABASE_VALID_KEY = re.compile(r"[A-Za-z0-9_/!.*'() &$=@;:+,?-]+")

# Todo lo que lee el bloque de media, para que nada venga del entorno del que corre
# las pruebas.
SUPABASE_ENV = {
    'DEBUG': 'False',
    'SECRET_KEY': 'solo-pruebas',
    'USE_S3': 'True',
    'AWS_ACCESS_KEY_ID': 'clave-de-prueba',
    'AWS_SECRET_ACCESS_KEY': 'secreto-de-prueba',
    'AWS_STORAGE_BUCKET_NAME': 'findmyworker',
    'AWS_S3_REGION_NAME': 'us-east-2',
    'AWS_S3_ENDPOINT_URL': ENDPOINT,
    'AWS_S3_CUSTOM_DOMAIN': '',
}


def load_settings(**env):
    """Ejecuta core/settings.py con estas variables de entorno, sin tocar los ajustes activos"""
    path = Path(settings.BASE_DIR) / 'core' / 'settings.py'
    spec = importlib.util.spec_from_file_location('settings_under_test', path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, env):
        spec.loader.exec_module(module)
    return module


def media_storage(loaded):
    """La storage de media tal como la crearía Django con esos ajustes"""
    aws_settings = {name: getattr(loaded, name) for name in dir(loaded) if name.startswith('AWS_')}
    media = loaded.STORAGES['default']
    with override_settings(**aws_settings):
        return import_string(media['BACKEND'])(**media['OPTIONS'])


class _Body:
    """Cuerpo de respuesta mínimo para AWSResponse"""

    def __init__(self, data=b''):
        self._data = data

    def stream(self, **kwargs):
        yield self._data


class MediaStorageSettingsTests(SimpleTestCase):
    """core/settings.py lleva la media al bucket y deja los estáticos en WhiteNoise"""

    def test_supabase_bucket_for_media_and_whitenoise_for_static(self):
        loaded = load_settings(**SUPABASE_ENV)

        media = loaded.STORAGES['default']
        self.assertEqual(media['BACKEND'], 'core.storage.MediaStorage')
        self.assertEqual(media['OPTIONS']['endpoint_url'], ENDPOINT)
        self.assertEqual(media['OPTIONS']['custom_domain'], PUBLIC_BASE.removeprefix('https://'))
        self.assertEqual(media['OPTIONS']['location'], 'media')
        self.assertEqual(loaded.MEDIA_URL, f'{PUBLIC_BASE}/media/')
        self.assertEqual(
            loaded.STORAGES['staticfiles']['BACKEND'],
            'whitenoise.storage.CompressedManifestStaticFilesStorage',
        )
        self.assertEqual(loaded.STATIC_URL, '/static/')

    def test_local_disk_without_use_s3(self):
        loaded = load_settings(**{**SUPABASE_ENV, 'USE_S3': 'False'})

        self.assertEqual(
            loaded.STORAGES['default'],
            {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        )
        self.assertEqual(
            loaded.STORAGES['staticfiles']['BACKEND'],
            'whitenoise.storage.CompressedManifestStaticFilesStorage',
        )
        self.assertEqual(loaded.MEDIA_URL, '/media/')

    def test_aws_when_there_is_no_endpoint(self):
        loaded = load_settings(**{**SUPABASE_ENV, 'AWS_S3_ENDPOINT_URL': ''})

        options = loaded.STORAGES['default']['OPTIONS']
        self.assertIsNone(options['endpoint_url'])
        self.assertEqual(options['custom_domain'], 'findmyworker.s3.us-east-2.amazonaws.com')
        self.assertEqual(loaded.AWS_S3_CLIENT_CONFIG.s3, {'addressing_style': 'auto'})

    def test_explicit_public_domain_wins_and_drops_the_scheme(self):
        loaded = load_settings(**{
            **SUPABASE_ENV,
            'AWS_S3_CUSTOM_DOMAIN': 'https://cdn.example.com/findmyworker/',
        })

        self.assertEqual(loaded.AWS_S3_CUSTOM_DOMAIN, 'cdn.example.com/findmyworker')
        self.assertEqual(loaded.MEDIA_URL, 'https://cdn.example.com/findmyworker/media/')

    def test_another_provider_needs_its_public_domain(self):
        with self.assertRaisesMessage(ImproperlyConfigured, 'AWS_S3_CUSTOM_DOMAIN'):
            load_settings(**{**SUPABASE_ENV, 'AWS_S3_ENDPOINT_URL': 'https://minio.example.com'})


class SupabaseUploadTests(SimpleTestCase):
    """Lo que el backend mandaría a Supabase al guardar una imagen"""

    def setUp(self):
        self.storage = media_storage(load_settings(**SUPABASE_ENV))
        self.sent = []
        client = self.storage.connection.meta.client
        client.meta.events.register('before-send.s3', self._intercept)

    def _intercept(self, request, event_name, **kwargs):
        operation = event_name.rsplit('.', 1)[-1]
        body = request.body.read() if hasattr(request.body, 'read') else request.body
        headers = {
            key.lower(): value.decode() if isinstance(value, bytes) else value
            for key, value in request.headers.items()
        }
        self.sent.append({
            'operation': operation,
            'method': request.method,
            'url': request.url,
            'headers': headers,
            'body': body,
        })
        if operation == 'HeadObject':  # el nombre está libre
            return AWSResponse(request.url, 404, {}, _Body())
        return AWSResponse(request.url, 200, {'ETag': '"etag-de-prueba"'}, _Body())

    def test_public_url_points_to_the_public_bucket(self):
        self.assertEqual(
            self.storage.url('portfolio/obra 1.png'),
            f'{PUBLIC_BASE}/media/portfolio/obra%201.png',
        )

    def test_upload_is_a_plain_signed_put_on_the_s3_endpoint(self):
        name = self.storage.save('avatars/foto.png', ContentFile(b'bytes-de-la-imagen'))

        self.assertEqual(name, 'avatars/foto.png')
        put = [request for request in self.sent if request['operation'] == 'PutObject']
        self.assertEqual(len(put), 1)
        put = put[0]
        self.assertEqual(put['method'], 'PUT')
        self.assertEqual(put['url'], f'{ENDPOINT}/findmyworker/media/avatars/foto.png')
        self.assertEqual(put['body'], b'bytes-de-la-imagen')

        headers = put['headers']
        self.assertEqual(headers['content-type'], 'image/png')
        self.assertEqual(headers['cache-control'], 'max-age=86400')
        self.assertIn('Credential=clave-de-prueba/', headers['authorization'])
        self.assertIn('/us-east-2/s3/aws4_request', headers['authorization'])
        # Supabase no admite ACL ni Content-MD5 en PutObject, y no lista las cabeceras
        # de checksum que boto3 1.36+ añade por defecto.
        unsupported = [
            header for header in headers
            if header.startswith('x-amz-checksum')
            or header in {'x-amz-sdk-checksum-algorithm', 'x-amz-trailer', 'x-amz-acl', 'content-md5'}
        ]
        self.assertEqual(unsupported, [])
        self.assertNotIn('content-encoding', headers)  # sin aws-chunked

    def assertSupabaseAcceptsKey(self, key):
        self.assertIsNotNone(SUPABASE_VALID_KEY.fullmatch(key), f'Supabase rechaza la clave {key!r}')

    def test_file_names_lose_their_accents(self):
        # generate_filename es lo que FileField aplica al nombre que devuelve upload_to.
        cases = {
            # La foto del portafolio de Lucía que el seed de la demo no pudo subir
            'portfolio/worker_6/demo_lucía_0.jpg': 'portfolio/worker_6/demo_lucia_0.jpg',
            'avatars/Foto de la señora Muñoz.JPG': 'avatars/Foto_de_la_senora_Munoz.JPG',
            'reviews/pingüino en el año nuevo.webp': 'reviews/pinguino_en_el_ano_nuevo.webp',
            'reviews/照片.png': 'reviews/file.png',  # nada que conservar en ASCII
        }
        for given, expected in cases.items():
            with self.subTest(given=given):
                name = self.storage.generate_filename(given)
                self.assertEqual(name, expected)
                self.assertSupabaseAcceptsKey(f'media/{name}')

    def test_an_accented_upload_only_sends_keys_that_supabase_accepts(self):
        name = self.storage.save(
            self.storage.generate_filename('portfolio/worker_6/demo_lucía_0.jpg'),
            ContentFile(b'bytes-de-la-foto'),
        )

        self.assertEqual(name, 'portfolio/worker_6/demo_lucia_0.jpg')
        self.assertEqual({request['operation'] for request in self.sent}, {'HeadObject', 'PutObject'})
        for request in self.sent:
            key = urllib.parse.unquote(request['url'].removeprefix(f'{ENDPOINT}/findmyworker/'))
            self.assertSupabaseAcceptsKey(key)


PUBLIC_TEST_BASE = 'https://public.example.test/media/'


def _serve_from_storage(url, timeout):
    """urlopen simulado: sirve el fichero que la URL nombra, como un bucket público"""
    name = urllib.parse.unquote(url.removeprefix(PUBLIC_TEST_BASE))
    with default_storage.open(name) as stored:
        return io.BytesIO(stored.read())


def _private_bucket(url, timeout):
    """urlopen simulado: un bucket privado responde 400 a la URL pública"""
    raise urllib.error.HTTPError(url, 400, 'Bad Request', None, None)


@override_settings(
    USE_S3=True,
    AWS_STORAGE_BUCKET_NAME='findmyworker',
    AWS_ACCESS_KEY_ID='clave-de-prueba',
    AWS_SECRET_ACCESS_KEY='secreto-de-prueba',
    STORAGES={
        'default': {
            'BACKEND': 'django.core.files.storage.InMemoryStorage',
            'OPTIONS': {'base_url': PUBLIC_TEST_BASE},
        },
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    },
)
class CheckS3CommandTests(SimpleTestCase):
    """check_s3 comprueba que el navegador pueda leer lo subido y no deja basura"""

    def _run(self):
        out = io.StringIO()
        call_command('check_s3', stdout=out)
        return out.getvalue()

    def _leftover_files(self):
        _dirs, files = default_storage.listdir('_s3_healthcheck')
        return files

    def test_public_bucket_passes(self):
        with patch('urllib.request.urlopen', side_effect=_serve_from_storage):
            output = self._run()

        # El fichero de prueba se nombra como una subida, con tilde incluida.
        self.assertRegex(output, r'write OK -> _s3_healthcheck/[0-9a-f]{32}_año\.txt')
        self.assertIn('public OK', output)
        self.assertIn('Storage is working', output)
        self.assertEqual(self._leftover_files(), [])

    def test_private_bucket_fails_and_still_deletes_the_test_file(self):
        with patch('urllib.request.urlopen', side_effect=_private_bucket):
            with self.assertRaisesMessage(CommandError, 'Is the bucket public?'):
                self._run()

        self.assertEqual(self._leftover_files(), [])

    @override_settings(
        USE_S3=False,
        STORAGES={
            'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
            'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
        },
    )
    def test_local_storage_skips_the_public_url(self):
        with patch('urllib.request.urlopen') as urlopen:
            output = self._run()

        urlopen.assert_not_called()
        self.assertIn('public URL check skipped', output)
        self.assertIn('Storage is working', output)
