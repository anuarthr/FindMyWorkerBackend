from decouple import config, Csv
from pathlib import Path
from urllib.parse import urlparse
from django.core.exceptions import ImproperlyConfigured
from django.utils.translation import gettext_lazy as _

BASE_DIR = Path(__file__).resolve().parent.parent

# SECURITY WARNING: don't run with debug turned on in production!
# Off unless the environment (or .env) says DEBUG=True: a deploy that forgets
# the variable must not boot in debug mode.
DEBUG = config('DEBUG', default=False, cast=bool)

# SECURITY WARNING: keep the secret key used in production secret!
# Required whenever DEBUG is off. The insecure fallback only exists so local
# development (DEBUG=True) works out of the box.
SECRET_KEY = config('SECRET_KEY', default='')
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured(
            "SECRET_KEY is required when DEBUG is False. Set it in the environment "
            "(or set DEBUG=True in your local .env)."
        )
    SECRET_KEY = 'django-insecure-local-development-only-not-for-production'

# Hosts permitidos para acceder a la aplicación.
# En producción: ALLOWED_HOSTS=tu-app.onrender.com,api.tudominio.com
ALLOWED_HOSTS = config(
    'ALLOWED_HOSTS',
    default='127.0.0.1,localhost,testserver',
    cast=Csv(),
)

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.gis',
    'django.contrib.postgres',
    'django_filters',
    'anymail',
    'users',
    'orders',
    'ai_traces',
    'ai_gateway',
    'intake',
    'hiring_agent',
    'knowledge',
    'agreements',
    'corsheaders',
    'channels',
    'rest_framework',
    'rest_framework_simplejwt',
    # Lista negra de refresh tokens: rotar o cerrar sesión los invalida de verdad
    'rest_framework_simplejwt.token_blacklist',
]


MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    # WhiteNoise serves the collected static files (admin CSS and JS) in production.
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'core.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'core.wsgi.application'

# Database.
# Prefer a single DATABASE_URL (e.g. Supabase / Render) when present, else fall
# back to discrete DB_* vars. The GIS PostGIS engine is forced in both cases.
DATABASE_URL = config('DATABASE_URL', default='')

if DATABASE_URL:
    import dj_database_url

    DATABASES = {
        'default': dj_database_url.parse(
            DATABASE_URL,
            conn_max_age=config('DB_CONN_MAX_AGE', default=600, cast=int),
            ssl_require=config('DB_SSL_REQUIRE', default=not DEBUG, cast=bool),
        )
    }
    DATABASES['default']['ENGINE'] = 'django.contrib.gis.db.backends.postgis'
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.contrib.gis.db.backends.postgis',
            'NAME': config('DB_NAME'),
            'USER': config('DB_USER'),
            'PASSWORD': config('DB_PASSWORD'),
            'HOST': config('DB_HOST'),
            'PORT': config('DB_PORT', cast=int),
            'CONN_MAX_AGE': config('DB_CONN_MAX_AGE', default=600, cast=int),
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

LANGUAGE_CODE = 'es'

TIME_ZONE = 'America/Bogota'

USE_I18N = True

USE_TZ = True

LANGUAGES = [
    ('es', _('Spanish')),
    ('en', _('English')),
]

LOCALE_PATHS = [
    BASE_DIR / 'locale',
]

# ============================================================================
# STATIC FILES CONFIGURATION
# ============================================================================

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

# Only include the project static dir if it actually exists, otherwise Django
# (and collectstatic) emit staticfiles.W004.
STATICFILES_DIRS = [
    BASE_DIR / 'static',
] if (BASE_DIR / 'static').exists() else []

# Static files (admin CSS and JS) always stay in the container, served by
# WhiteNoise, also when media goes to a bucket: the image build runs
# collectstatic (Dockerfile) and must not depend on the bucket being reachable,
# nor on any other setting of the deploy. DEBUG uses the plain backend to
# avoid manifest lookups during runserver.
_STATIC_BACKEND = (
    "django.contrib.staticfiles.storage.StaticFilesStorage"
    if DEBUG
    else "whitenoise.storage.CompressedManifestStaticFilesStorage"
)

# ============================================================================
# MEDIA FILES: S3-COMPATIBLE BUCKET (HU4)
# ============================================================================

# Uploads (avatars, portfolio) go to an S3-compatible bucket when USE_S3 is on:
# Supabase Storage in production (docs/DEPLOYMENT.md, section 3), or AWS S3 when
# AWS_S3_ENDPOINT_URL is empty. Otherwise they stay on the local disk, which
# Render wipes on every deploy. Read with decouple (not os.getenv) so local
# development picks the value up from .env.
USE_S3 = config('USE_S3', default=False, cast=bool)


def _public_media_domain(custom_domain, endpoint_url, bucket, region):
    """Host (and path) that serves the bucket's files to browsers, without the scheme."""
    if custom_domain:  # e.g. a CDN in front of the bucket
        return custom_domain.split('://', 1)[-1].rstrip('/')
    endpoint_host = urlparse(endpoint_url or '').hostname or ''
    if endpoint_host.endswith('.supabase.co'):
        # Supabase serves public buckets from the project URL, not from the S3 endpoint.
        project_ref = endpoint_host.split('.')[0]
        return f"{project_ref}.supabase.co/storage/v1/object/public/{bucket}"
    if endpoint_url:
        raise ImproperlyConfigured(
            "AWS_S3_ENDPOINT_URL is not a Supabase endpoint "
            "(https://<project-ref>.storage.supabase.co/storage/v1/s3). For another "
            "provider, set AWS_S3_CUSTOM_DOMAIN to the public host (and path) of the bucket."
        )
    # AWS virtual-hosted URL with the region: the legacy
    # "{bucket}.s3.amazonaws.com" only resolves for us-east-1.
    return f"{bucket}.s3.{region}.amazonaws.com"


if USE_S3:
    from botocore.config import Config as BotoConfig

    AWS_ACCESS_KEY_ID = config('AWS_ACCESS_KEY_ID', default='')
    AWS_SECRET_ACCESS_KEY = config('AWS_SECRET_ACCESS_KEY', default='')
    AWS_STORAGE_BUCKET_NAME = config('AWS_STORAGE_BUCKET_NAME', default='')
    AWS_S3_REGION_NAME = config('AWS_S3_REGION_NAME', default='us-east-1')
    # S3 API of another provider. Supabase shows it on its Storage S3 page:
    # https://<project-ref>.storage.supabase.co/storage/v1/s3
    AWS_S3_ENDPOINT_URL = config('AWS_S3_ENDPOINT_URL', default='').rstrip('/') or None
    AWS_S3_CUSTOM_DOMAIN = _public_media_domain(
        config('AWS_S3_CUSTOM_DOMAIN', default=''),
        AWS_S3_ENDPOINT_URL,
        AWS_STORAGE_BUCKET_NAME,
        AWS_S3_REGION_NAME,
    )
    AWS_S3_FILE_OVERWRITE = False
    AWS_QUERYSTRING_AUTH = False  # Public URLs without query string tokens
    # Browser cache for the uploaded images (1 day).
    AWS_S3_OBJECT_PARAMETERS = {"CacheControl": "max-age=86400"}
    AWS_S3_CLIENT_CONFIG = BotoConfig(
        signature_version="s3v4",
        # Other providers expose the bucket as a path of the endpoint, not as a
        # subdomain (Supabase's samples use forcePathStyle).
        s3={"addressing_style": "path" if AWS_S3_ENDPOINT_URL else "auto"},
        # boto3 1.36+ adds checksum headers to every upload, and Supabase does not
        # list them as supported for PutObject. Send them only when an operation
        # requires them, as boto3 did before.
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
        # Give up quickly on an unreachable bucket instead of holding a request
        # (or the boot check) for minutes.
        connect_timeout=5,
        read_timeout=30,
    )

    _MEDIA_STORAGE = {
        # S3Storage that drops the accents from file names, because Supabase
        # rejects object keys that are not ASCII (core/storage.py).
        "BACKEND": "core.storage.MediaStorage",
        "OPTIONS": {
            "bucket_name": AWS_STORAGE_BUCKET_NAME,
            "region_name": AWS_S3_REGION_NAME,
            "endpoint_url": AWS_S3_ENDPOINT_URL,
            "client_config": AWS_S3_CLIENT_CONFIG,
            "custom_domain": AWS_S3_CUSTOM_DOMAIN,
            "file_overwrite": AWS_S3_FILE_OVERWRITE,
            "querystring_auth": AWS_QUERYSTRING_AUTH,
            "object_parameters": AWS_S3_OBJECT_PARAMETERS,
            "location": "media",  # files live under media/ in the bucket
        },
    }
    # Public base URL (includes the location prefix)
    MEDIA_URL = f"https://{AWS_S3_CUSTOM_DOMAIN}/media/"
else:
    _MEDIA_STORAGE = {"BACKEND": "django.core.files.storage.FileSystemStorage"}
    MEDIA_URL = "/media/"
    MEDIA_ROOT = BASE_DIR / "media"

STORAGES = {
    "default": _MEDIA_STORAGE,
    "staticfiles": {"BACKEND": _STATIC_BACKEND},
}

# ============================================================================
# DJANGO CONFIGURATION
# ============================================================================

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

AUTH_USER_MODEL = 'users.User'

# Configuración de Django REST Framework
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    # Paginación
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 10,  # Default: 10 items por página
    # Formato de respuesta JSON por defecto
    'DEFAULT_RENDERER_CLASSES': (
        'rest_framework.renderers.JSONRenderer',
    ),
    # Parser por defecto (las vistas con carga de archivos añaden MultiPartParser)
    'DEFAULT_PARSER_CLASSES': (
        'rest_framework.parsers.JSONParser',
        'rest_framework.parsers.MultiPartParser',
        'rest_framework.parsers.FormParser',
    ),
    # Throttling (Rate Limiting) para prevenir abuso
    'DEFAULT_THROTTLE_CLASSES': [
        'core.throttles.AnonRateThrottle',
        'core.throttles.UserRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': '100/hour',    # Usuarios no autenticados
        'user': '1000/hour',   # Usuarios autenticados (general)
        'reviews': '10/hour',  # Específico para crear reviews
        # Throttling para sistema de recomendación (HU2)
        'recommendation_search': '60/min',       # Búsquedas de recomendación
        'recommendation_search_anon': '20/min',  # Búsquedas anónimas
        'recommendation_feedback': '60/min',     # Clics en los resultados
        'recommendation_analytics': '30/min',    # Analytics/métricas
        'recommendation_health': '10/min',       # Health checks
        # Registro: por dirección, también con sesión.
        'register': '20/hour',
        # Recuperación de contraseña: limita el envío de correos y los intentos
        # de confirmación por IP. Los límites por cuenta (contraseñas equivocadas y
        # enlaces para elegir otra) están en users/account_limits.py.
        'password_reset': '5/hour',
        'password_reset_confirm': '20/hour',
        # «Cuéntame qué pasa» (IA-02): cada llamada puede gastar cuota del modelo.
        'intake': '10/min',
        # El agente de contratación (IA-04): empezar una conversación y cada mensaje.
        'agent': '10/min',
    }
}

# Configuración de JWT (JSON Web Tokens)
from datetime import timedelta

SIMPLE_JWT = {
    # Duración del token de acceso
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=60),
    # Duración del token de refresco
    'REFRESH_TOKEN_LIFETIME': timedelta(days=1),
    # Rotar refresh token al usarlo
    'ROTATE_REFRESH_TOKENS': True,
    # Blacklist de refresh tokens usados
    'BLACKLIST_AFTER_ROTATION': True,
    # Algoritmo de encriptación
    'ALGORITHM': 'HS256',
    # Claims adicionales
    'AUTH_HEADER_TYPES': ('Bearer',),
    'USER_ID_FIELD': 'id',
    'USER_ID_CLAIM': 'user_id',
}

ASGI_APPLICATION = 'core.asgi.application'

# Redis backs both the Channels transport and the Django cache (TF-IDF model).
# It is OPTIONAL: on a single-instance deployment (Render free tier runs with
# WEB_CONCURRENCY=1, i.e. one process) the in-memory channel layer and the
# local-memory cache work reliably without an external Redis, removing a failure
# point. Set USE_REDIS=True (and provide REDIS_URL) only when scaling to multiple
# workers/instances, where the in-memory backends can't share state.
USE_REDIS = config('USE_REDIS', default=False, cast=bool)
REDIS_URL = config('REDIS_URL', default='')

if USE_REDIS:
    # Managed free tiers often expose only db 0 and forbid SELECT, so URL mode
    # shares one db and relies on key prefixes to stay separate.
    if REDIS_URL:
        _channel_hosts = [REDIS_URL]
        _cache_location = REDIS_URL
    else:
        _redis_host = config('REDIS_HOST', default='127.0.0.1')
        _redis_port = config('REDIS_PORT', default=6379, cast=int)
        _channel_hosts = [(_redis_host, _redis_port)]
        _cache_location = f"redis://{_redis_host}:{_redis_port}/1"

    CHANNEL_LAYERS = {
        'default': {
            'BACKEND': 'channels_redis.core.RedisChannelLayer',
            'CONFIG': {
                'hosts': _channel_hosts,
                'prefix': 'findmyworker:asgi',
            },
        },
    }
    CACHES = {
        'default': {
            'BACKEND': 'django_redis.cache.RedisCache',
            'LOCATION': _cache_location,
            'OPTIONS': {
                'CLIENT_CLASS': 'django_redis.client.DefaultClient',
            },
            'KEY_PREFIX': 'findmyworker',
            'TIMEOUT': 86400,  # Default: 24 horas
        },
        # Intentos de entrar, de registrarse y de pedir otra contraseña.
        'account_limits': {
            'BACKEND': 'django_redis.cache.RedisCache',
            'LOCATION': _cache_location,
            'OPTIONS': {
                'CLIENT_CLASS': 'django_redis.client.DefaultClient',
            },
            'KEY_PREFIX': 'findmyworker-account-limits',
        },
    }
else:
    # In-memory backends — no external Redis required. Valid only for a single
    # process; chat groups and the TF-IDF cache live in that process's memory.
    CHANNEL_LAYERS = {
        'default': {
            'BACKEND': 'channels.layers.InMemoryChannelLayer',
        },
    }
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'findmyworker-locmem',
            'TIMEOUT': 86400,  # Default: 24 horas
        },
        # Intentos de entrar, de registrarse y de pedir otra contraseña. Aparte de la otra
        # caché, que guarda 300 entradas como mucho (el modelo de búsqueda entre ellas): aquí
        # hay una por cada correo que se prueba. 10.000 ocupan unos 3,4 MB (medido el 2026-12-24).
        'account_limits': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'findmyworker-account-limits',
            'OPTIONS': {'MAX_ENTRIES': 10_000},
        },
    }

# Configuración de CORS (Cross-Origin Resource Sharing).
# En producción: CORS_ALLOWED_ORIGINS=https://tu-frontend.com
CORS_ALLOWED_ORIGINS = config(
    'CORS_ALLOWED_ORIGINS',
    default='http://localhost:5173,http://127.0.0.1:5173',
    cast=Csv(),
)

# Orígenes confiables para CSRF (necesario para el admin de Django tras un proxy
# HTTPS como Render). Debe incluir el esquema: https://tu-app.onrender.com
CSRF_TRUSTED_ORIGINS = config('CSRF_TRUSTED_ORIGINS', default='', cast=Csv())

# Permitir cookies en peticiones CORS
CORS_ALLOW_CREDENTIALS = True

# Headers permitidos en peticiones CORS
CORS_ALLOW_HEADERS = [
    'accept',
    'accept-encoding',
    'authorization',
    'content-type',
    'dnt',
    'origin',
    'user-agent',
    'x-csrftoken',
    'x-requested-with',
]

# Headers de la respuesta que la web puede leer: cuánto hay que esperar tras un 429
CORS_EXPOSE_HEADERS = ['retry-after']

# ============================================================================
# EMAIL (recuperación de contraseña)
# ============================================================================
# En local (DEBUG=True) los correos se imprimen en la consola del servidor.
# En producción salen por la API HTTPS del proveedor (Anymail) o por SMTP.
# Render free bloquea la salida por los puertos de SMTP (25, 465 y 587), así que
# allí hace falta la API: EMAIL_BACKEND=anymail.backends.<proveedor>.EmailBackend
# y su clave en ANYMAIL_<PROVEEDOR>_API_KEY (ver docs/DEPLOYMENT.md, sección 4).
# Las credenciales van en variables de entorno, nunca en el código.
EMAIL_BACKEND = config(
    'EMAIL_BACKEND',
    default=(
        'django.core.mail.backends.console.EmailBackend'
        if DEBUG
        else 'django.core.mail.backends.smtp.EmailBackend'
    ),
)
EMAIL_HOST = config('EMAIL_HOST', default='localhost')
EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_USE_SSL = config('EMAIL_USE_SSL', default=False, cast=bool)
EMAIL_TIMEOUT = config('EMAIL_TIMEOUT', default=10, cast=int)
DEFAULT_FROM_EMAIL = config(
    'DEFAULT_FROM_EMAIL',
    default='FindMyWorker <no-reply@findmyworker.local>',
)

# Anymail: misma espera máxima que SMTP, y las claves de los proveedores que se
# usan (variables ANYMAIL_<PROVEEDOR>_<AJUSTE>). Solo entran las que tienen valor:
# si falta la del proveedor elegido, el envío falla con un error de configuración
# claro en vez de un rechazo del proveedor.
ANYMAIL = {'REQUESTS_TIMEOUT': EMAIL_TIMEOUT}
for _name in ('BREVO_API_KEY', 'RESEND_API_KEY', 'MAILJET_API_KEY', 'MAILJET_SECRET_KEY'):
    if _value := config(f'ANYMAIL_{_name}', default=''):
        ANYMAIL[_name] = _value

# URL pública del frontend. Los enlaces de los correos apuntan aquí
# (por ejemplo, {FRONTEND_URL}/reset-password?uid=...&token=...).
FRONTEND_URL = config('FRONTEND_URL', default='http://localhost:5173').rstrip('/')

# Vigencia del enlace de recuperación, en segundos (Django trae 3 días por defecto).
PASSWORD_RESET_TIMEOUT = config('PASSWORD_RESET_TIMEOUT', default=60 * 60, cast=int)

# ============================================================================
# «CUÉNTAME QUÉ PASA» (IA-02): un modelo de lenguaje convierte la descripción
# del cliente en una solicitud (oficio, urgencia, resumen y palabras para buscar).
# Ver docs/PROBLEM_INTAKE.md.
# ============================================================================
# LLM_PROVIDER:
#   openai     una API compatible con OpenAI (por defecto, la de Groq), a través
#              de la pasarela de modelos. Sin LLM_API_KEY contestan las reglas,
#              como con «off».
#   simulated  las respuestas que dio un modelo real a la evaluación
#              (intake/eval/recorded); cualquier otro texto, las reglas.
#   off        solo las reglas de palabras clave.
LLM_PROVIDER = config('LLM_PROVIDER', default='simulated')
LLM_BASE_URL = config('LLM_BASE_URL', default='https://api.groq.com/openai/v1')
LLM_MODEL = config('LLM_MODEL', default='openai/gpt-oss-20b')
LLM_API_KEY = config('LLM_API_KEY', default='')
# Segundos que se espera al modelo. Si detrás hay otro a quien preguntar, como mucho 5.
LLM_TIMEOUT_SECONDS = config('LLM_TIMEOUT_SECONDS', default=12, cast=float)
# Pasarela de modelos (IA-12, docs/AI_GATEWAY.md). Si LLM_MODEL no puede contestar (sin
# cuota, en pausa, caído o con una respuesta que no sirve), contesta el siguiente de esta
# lista, por su nombre en ai_gateway/catalog.py. Solo entra un modelo que pasó la misma
# evaluación que el titular; vacía, no hay respaldo y contestan las reglas.
LLM_FALLBACKS = config('LLM_FALLBACKS', default='groq:gpt-oss-120b', cast=Csv())
# Quién contesta primero: priority (el orden de la lista), round_robin, most_quota_left o
# lowest_latency.
LLM_ROUTING = config('LLM_ROUTING', default='priority')
# Segundos para todos los intentos de una petición. La web espera 60.
LLM_DEADLINE_SECONDS = config('LLM_DEADLINE_SECONDS', default=20, cast=float)
# Esfuerzo de razonamiento, para los modelos que lo aceptan (gpt-oss); vacío no lo envía.
LLM_REASONING_EFFORT = config('LLM_REASONING_EFFORT', default='low')
# Llamadas a LLM_MODEL en 24 horas, por debajo de la cuota gratuita del proveedor: al
# llegar, contestan los respaldos y, cuando nadie tiene cuota, las reglas. Los respaldos
# llevan sus propios límites (ai_gateway/catalog.py). Cada llamada es una petición, y Groq
# da 100 al día por modelo para toda la cuenta (plan gratuito, consultado el 2026-12-23).
# Vuelven de una en una, cada 864 segundos: por eso son 24 horas seguidas y no un día de
# calendario. Los tokens dan para más: 90 llamadas son unos 129.000 de los 200.000 diarios
# (docs/PROBLEM_INTAKE.md, «Límites y costo cero»).
LLM_DAILY_REQUEST_LIMIT = config('LLM_DAILY_REQUEST_LIMIT', default=90, cast=int)
# Tokens de LLM_MODEL en 24 horas, los de la cuota gratuita del proveedor.
LLM_DAILY_TOKEN_QUOTA = config('LLM_DAILY_TOKEN_QUOTA', default=200_000, cast=int)

# ============================================================================
# TRAZAS DE LA IA (IA-15): los pasos de cada respuesta, con OpenTelemetry y en la base,
# durante dos semanas. Nunca guardan un texto. Ver docs/AI_TRACES.md.
# ============================================================================
AI_TRACES = config('AI_TRACES', default=True, cast=bool)

# ============================================================================
# AGENTE DE CONTRATACIÓN (IA-04): conversa, busca y propone; nunca crea una orden.
# Usa el modelo de LLM_MODEL y, sin él, unas reglas. Ver docs/AGENT_API.md.
# ============================================================================
# Apagado, GET /api/agent/ lo dice y las demás direcciones contestan 404, como si no existieran.
HIRING_AGENT_ENABLED = config('HIRING_AGENT_ENABLED', default=False, cast=bool)
# El agente deja de usar el modelo cuando se han gastado estas peticiones en 24 horas, las
# suyas y las de «Cuéntame qué pasa»: las demás de LLM_DAILY_REQUEST_LIMIT quedan para
# «Cuéntame qué pasa», y a los respaldos el agente no les pregunta. Un turno gasta dos o
# tres. Con 0, el agente contesta siempre con las reglas.
HIRING_AGENT_DAILY_REQUEST_LIMIT = config('HIRING_AGENT_DAILY_REQUEST_LIMIT', default=40, cast=int)
# Mensajes de una misma cuenta que contesta el modelo en 24 horas; los siguientes, las reglas.
HIRING_AGENT_DAILY_TURNS_PER_PERSON = config('HIRING_AGENT_DAILY_TURNS_PER_PERSON', default=8, cast=int)

# ============================================================================
# FUENTES CON BÚSQUEDA (IA-13): preguntas contestadas con pasajes literales.
# Ver docs/KNOWLEDGE_RAG.md.
# ============================================================================
# Los vectores los calcula Cloudflare Workers AI (bge-m3). Sin las dos variables no
# se llama a nadie y la búsqueda es solo por palabras.
CLOUDFLARE_ACCOUNT_ID = config('CLOUDFLARE_ACCOUNT_ID', default='')
CLOUDFLARE_API_TOKEN = config('CLOUDFLARE_API_TOKEN', default='')
KNOWLEDGE_EMBEDDINGS_TIMEOUT = config('KNOWLEDGE_EMBEDDINGS_TIMEOUT', default=8, cast=float)
# Respuestas redactadas con citas (/api/knowledge/answer/). Apagadas por defecto: encendidas,
# cada pregunta nueva es una llamada a gpt-oss-120b en Groq, con LLM_API_KEY.
KNOWLEDGE_ANSWERS = config('KNOWLEDGE_ANSWERS', default=False, cast=bool)
# Ese modelo es también el respaldo de «Cuéntame qué pasa». Cuando lleva estas llamadas en 24
# horas, las haya hecho quien las haya hecho, se deja de redactar: de sus 90, al menos 50
# quedan siempre para la otra función.
KNOWLEDGE_DAILY_REQUEST_LIMIT = config('KNOWLEDGE_DAILY_REQUEST_LIMIT', default=40, cast=int)
# Antes de enseñar una respuesta redactada, gpt-oss-20b lee cada frase con el pasaje que cita, y la
# que no esté en él la detiene. Es otra llamada, con ese mismo nivel. Sin KNOWLEDGE_ANSWERS no hace nada.
KNOWLEDGE_REVIEW = config('KNOWLEDGE_REVIEW', default=True, cast=bool)

# ============================================================================
# «¿QUÉ ACORDAMOS?» (IA-05): lo que dice el chat de una orden, con el mensaje de cada dato.
# Ver docs/CHAT_AGREEMENTS.md.
# ============================================================================
# Apagado por defecto: contestan unas reglas, sin salir del servidor. Encendido, el texto del
# chat va a gpt-oss-120b en Groq con los datos personales tapados, con LLM_API_KEY.
CHAT_AGREEMENTS = config('CHAT_AGREEMENTS', default=False, cast=bool)
# El mismo modelo y el mismo nivel que KNOWLEDGE_DAILY_REQUEST_LIMIT: cuando lleva estas llamadas
# en 24 horas, de cualquiera, contestan las reglas y el resto queda para «Cuéntame qué pasa».
CHAT_AGREEMENTS_DAILY_REQUEST_LIMIT = config('CHAT_AGREEMENTS_DAILY_REQUEST_LIMIT', default=40, cast=int)

# Configuración de logging para producción y debugging
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    # Sin correos: los que traiga una excepción salen como [correo] (core/log_format.py)
    'formatters': {
        'verbose': {
            'class': 'core.log_format.EmailFreeFormatter',
            'format': '{levelname} {asctime} {module} {process:d} {thread:d} {message}',
            'style': '{',
        },
        'simple': {
            'class': 'core.log_format.EmailFreeFormatter',
            'format': '{levelname} {asctime} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'simple',
        },
        'file': {
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': BASE_DIR / 'logs' / 'django.log',
            'maxBytes': 1024 * 1024 * 10,  # 10 MB
            'backupCount': 5,
            'formatter': 'verbose',
        },
    },
    'loggers': {
        'django': {
            'handlers': ['console', 'file'],
            'level': 'INFO',
            'propagate': False,
        },
        'core': {
            'handlers': ['console', 'file'],
            'level': 'INFO',
            'propagate': False,
        },
        'orders': {
            'handlers': ['console', 'file'],
            'level': 'DEBUG' if DEBUG else 'INFO',
            'propagate': False,
        },
        'users': {
            'handlers': ['console', 'file'],
            'level': 'DEBUG' if DEBUG else 'INFO',
            'propagate': False,
        },
    },
}

# Configuraciones de seguridad adicionales para producción
if not DEBUG:
    # Render/Heroku/etc. terminan TLS en un proxy y reenvían por HTTP interno.
    # Sin esto, SECURE_SSL_REDIRECT entraría en un bucle de redirección infinito.
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

    # Forzar HTTPS
    SECURE_SSL_REDIRECT = config('SECURE_SSL_REDIRECT', default=True, cast=bool)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

    # Protección HSTS (HTTP Strict Transport Security)
    SECURE_HSTS_SECONDS = 31536000  # 1 año
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True

    # Otras configuraciones de seguridad
    SECURE_BROWSER_XSS_FILTER = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = 'DENY'