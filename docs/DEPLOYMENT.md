# Despliegue - FindMyWorker Backend (Render + Supabase)

Guía para desplegar el backend (Django + GeoDjango + Channels) con Docker en Render,
usando Supabase para Postgres/PostGIS y para la media (Supabase Storage).

## Arquitectura de producción

| Componente | Servicio | Notas |
|------------|----------|-------|
| API + WebSockets | Render (Docker, daphne ASGI) | Sirve HTTP y `ws://` en el mismo proceso |
| Base de datos | Supabase Postgres + PostGIS | **Session pooler** (puerto 5432) |
| Redis | Render Key Value (o Upstash) | Channels transport + cache TF-IDF |
| Media (avatars/portfolio) | Supabase Storage (API compatible con S3) | `USE_S3=True` (sección 3) |
| Static (admin) | WhiteNoise, desde el contenedor | Siempre: el arranque no depende del bucket |

## 1. Base de datos (Supabase)

1. Crea el proyecto en Supabase.
2. En el SQL Editor, habilita PostGIS:
   ```sql
   create extension if not exists postgis;
   ```
   pgvector no hace falta habilitarla a mano: la activa la migración de `knowledge`, en
   el esquema `extensions`. Si esa migración fallara, el despliegue se detiene; se puede
   comprobar antes y habilitarla aquí mismo (la migración ve que ya está y sigue):
   ```sql
   select name, default_version, installed_version from pg_available_extensions where name = 'vector';
   create extension vector with schema extensions;
   ```
3. Copia la cadena del **Session pooler**: en el panel del proyecto, **Connect → Session
   pooler**. El host es `aws-<n>-<región>.pooler.supabase.com`, el puerto **5432** y el
   usuario `postgres.<ref-del-proyecto>`. Cambia `[YOUR-PASSWORD]` por la contraseña de la
   base; si lleva `@`, `#`, `/`, `:` o `?`, codifícalos en la URL (`@` se escribe `%40`).
   - No uses la conexión directa (`db.<ref-del-proyecto>.supabase.co`): solo tiene IPv6,
     salvo con el complemento IPv4 de pago de Supabase, y desde Render no sirve.
   - El pooler en modo *transaction* (puerto 6543) está pensado para conexiones cortas,
     como las de funciones serverless. Este backend mantiene sus conexiones abiertas
     (`DB_CONN_MAX_AGE`), así que usa el modo sesión.
4. Úsala como `DATABASE_URL`.
5. Si Render reinicia la instancia una y otra vez y el log muestra
   `FATAL: (EAUTHQUERY) authentication query failed: connection to database not available`,
   el pooler no logró conectarse a la base (por ejemplo, con el proyecto pausado o
   reiniciándose). Comprueba en Supabase que el proyecto esté activo y vuelve a desplegar.

## 2. Redis

- **Opción A (incluida en `render.yaml`):** servicio Key Value de Render. `REDIS_URL`
  se inyecta automáticamente vía `fromService`.
- **Opción B (Upstash):** crea una base Redis, copia la URL `rediss://...` y ponla
  manualmente en `REDIS_URL` (borra el servicio `keyvalue` del blueprint).

## 3. Media (Supabase Storage)

Los avatares y las fotos del portafolio se guardan en un bucket de Supabase Storage a
través de su API compatible con S3, con la misma librería (django-storages) que servía
para AWS S3. Los estáticos del admin no van al bucket: los sirve WhiteNoise desde el
contenedor, así que el arranque no depende de él.

1. En el panel de Supabase, en **Storage**, crea un bucket (por ejemplo `findmyworker`)
   y márcalo como público. Los buckets son privados por defecto, y con uno privado el
   navegador no puede cargar las imágenes.
2. En la página de configuración S3 de Storage
   (`https://supabase.com/dashboard/project/<ref-del-proyecto>/storage/s3`):
   - activa la conexión por el protocolo S3 si está apagada;
   - copia el **endpoint** (`https://<ref-del-proyecto>.storage.supabase.co/storage/v1/s3`)
     y la **región**;
   - genera un par de claves de acceso (Access Key ID y Secret Access Key). Dan acceso
     completo a todos los buckets y se saltan las políticas RLS: van solo en las
     variables de Render, nunca en el frontend ni en el repositorio.
3. Variables:

   | Variable | Valor |
   |----------|-------|
   | `USE_S3` | `True` |
   | `AWS_ACCESS_KEY_ID` | Access Key ID de Supabase |
   | `AWS_SECRET_ACCESS_KEY` | Secret Access Key de Supabase |
   | `AWS_STORAGE_BUCKET_NAME` | nombre del bucket |
   | `AWS_S3_REGION_NAME` | región de la página S3 |
   | `AWS_S3_ENDPOINT_URL` | endpoint de la página S3 |

   La URL pública de cada imagen se deduce del endpoint:
   `https://<ref-del-proyecto>.supabase.co/storage/v1/object/public/<bucket>/media/...`.
   `AWS_S3_CUSTOM_DOMAIN` solo hace falta con otro proveedor o con una CDN delante. Si
   el endpoint no es de Supabase y falta esa variable, el servidor no arranca y el log
   dice qué poner.
4. Cada arranque comprueba el bucket con `python manage.py check_s3`: sube un fichero
   pequeño, lo lee, lo pide por su URL pública sin credenciales (como el navegador) y
   lo borra. En el log de Render, busca `==> Checking media storage`: termina en
   `Storage is working` o en el error; `Is the bucket public?` indica un bucket privado.
   Si la comprobación falla o tarda más de 90 s, el arranque sigue, pero las subidas o
   las imágenes no funcionarán. En local: `USE_S3=True python manage.py check_s3`.
5. Las fotos de la demo se crean junto con los trabajadores de la demo. Si las anteriores
   estaban en otro sitio, reinicia la demo con `SEED_DEMO_RESET` (ver Notas) para que
   se vuelvan a crear en el bucket.

En el plan gratuito de Supabase cada fichero puede pesar hasta 50 MB (consultado el
2026-12-03); el backend ya limita cada foto a 5 MB (`users/constants.py`).

Toda foto nueva se guarda derecha y solo con la imagen, sin EXIF ni XMP
(`users/photos.py`). Las que ya estaban en el bucket las limpia `clean_stored_photos`. Como
el plan gratuito de Render no da terminal, allí lo corre el arranque: pon en
`CLEAN_STORED_PHOTOS` la fecha de hoy (`AAAA-MM-DD`, hora de Colombia) y vuelve a desplegar.
En el log de Render, busca `==> Cleaning stored photos`: sale una línea por cada foto que
vuelve a guardar y, al final, el recuento (`Files: 40. Photos with a location: 2.`).

- Se hace una sola vez. Al terminar deja en el bucket `media/clean_stored_photos.txt`, con
  la fecha, y los demás arranques de ese día, también al despertar, solo leen ese fichero.
  Pasado ese día la variable se ignora.
- Tiene 4 min. Si no le bastan, el log dice
  `WARN: stopped after 4m: stored photos not all cleaned`, y el siguiente arranque de ese día
  lo intenta otra vez, sin volver a guardar las que ya están limpias.
- Si una foto no se puede volver a guardar, por ejemplo porque está cortada, se queda como
  estaba y el log dice cuál es: hay que cambiarla o borrarla a mano.

Con una terminal (en local, con las variables del punto 3, o en un plan de pago) es el mismo
comando:

```bash
USE_S3=True python manage.py clean_stored_photos            # cuenta las que traen ubicación y no cambia nada
USE_S3=True python manage.py clean_stored_photos --rewrite  # vuelve a guardar esas, ya limpias
```

La primera línea que escribe dice sobre qué almacenamiento trabaja. No toca la base de datos
ni cambia la URL de ninguna foto. Las fotos se sirven con un día de caché
(`AWS_S3_OBJECT_PARAMETERS`), así que la copia anterior puede tardar hasta un día en dejar de
verse.

Supabase solo acepta nombres de fichero en ASCII (letras sin tildes ni eñes, cifras y
unos pocos símbolos) y responde `400 Bad Request` a cualquier otro. Las fotos que sube la
gente se guardan con un nombre al azar, que cumple esa regla. A cualquier otro fichero se
le quitan las tildes del nombre al subirlo (ver `core/storage.py`).

**Con AWS S3:** deja `AWS_S3_ENDPOINT_URL` vacío. El bucket necesita lectura pública de
los objetos y un usuario IAM con `s3:PutObject`, `s3:GetObject`, `s3:DeleteObject` y
`s3:ListBucket`. La URL pública es `<bucket>.s3.<región>.amazonaws.com`, o la de
`AWS_S3_CUSTOM_DOMAIN` si pones CloudFront delante.

## 4. Email transaccional

La recuperación de contraseña envía un enlace por correo. Con `DEBUG=True` el correo se
imprime en la consola del servidor; en producción sale por la API HTTPS del proveedor o
por SMTP.

El plan gratuito de Render bloquea la salida por los puertos de SMTP (25, 465 y 587; ver
<https://render.com/docs/free>). En ese plan el correo tiene que salir por la API del
proveedor, y para eso el backend usa [Anymail](https://anymail.dev/en/stable/).

1. Crea una cuenta en un proveedor que Anymail soporte y verifica el remitente o el
   dominio. Brevo, Resend y Mailjet tienen plan gratuito; revisa sus límites al crear
   la cuenta.
2. Crea una clave de API y configura estas variables:

   | Proveedor | `EMAIL_BACKEND` | Clave |
   |-----------|-----------------|-------|
   | Brevo | `anymail.backends.brevo.EmailBackend` | `ANYMAIL_BREVO_API_KEY` |
   | Resend | `anymail.backends.resend.EmailBackend` | `ANYMAIL_RESEND_API_KEY` |
   | Mailjet | `anymail.backends.mailjet.EmailBackend` | `ANYMAIL_MAILJET_API_KEY` y `ANYMAIL_MAILJET_SECRET_KEY` |

   Para otro proveedor de Anymail, añade su clave a `ANYMAIL` en `core/settings.py`.
3. Pon en `DEFAULT_FROM_EMAIL` el remitente verificado, por ejemplo
   `FindMyWorker <no-reply@tu-dominio.com>`.

   Con Resend y sin dominio verificado, el remitente es
   `FindMyWorker <onboarding@resend.dev>` y solo llegan los correos dirigidos al email
   de la cuenta de Resend: a cualquier otro destinatario la API responde 403 y el
   backend lo deja en el log. Para enviar a todos los usuarios hay que verificar un
   dominio propio en Resend (ver <https://resend.com/docs/api-reference/errors>). Su
   plan gratuito incluía 3.000 correos al mes y 100 al día (consultado el 2026-12-03).
4. Pon en `FRONTEND_URL` la URL pública del frontend, sin barra final. El enlace del
   correo queda como `{FRONTEND_URL}/reset-password?uid=...&token=...` y vence en una
   hora (`PASSWORD_RESET_TIMEOUT`).

En un plan de pago, o con un proveedor que acepte SMTP en un puerto que no esté
bloqueado, también sirve SMTP: deja `EMAIL_BACKEND` sin definir y rellena `EMAIL_HOST`,
`EMAIL_PORT`, `EMAIL_HOST_USER` y `EMAIL_HOST_PASSWORD`.

Si el envío falla, la API responde igual (no revela si el email existe) y deja el error
en el log. La espera máxima por el proveedor es `EMAIL_TIMEOUT` (10 segundos por defecto).

## 5. Render

### Con Blueprint (recomendado)
1. Sube el repo a GitHub.
2. En Render: **New → Blueprint**, apunta al repo. Detecta `render.yaml`.
3. Completa las variables `sync: false`: `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`,
   `CORS_ALLOWED_ORIGINS`, `DATABASE_URL`, `FRONTEND_URL`, las de email y las de la
   media (sección 3).
   - `ALLOWED_HOSTS`: el host de Render, p.ej. `findmyworker-backend.onrender.com`
   - `CSRF_TRUSTED_ORIGINS`: `https://findmyworker-backend.onrender.com`
   - `CORS_ALLOWED_ORIGINS`: el dominio del frontend.
4. Deploy. La imagen ya trae los estáticos: `collectstatic` corre al construirla. El
   `entrypoint.sh` corre `migrate` y, en un solo proceso (`boot_tasks`), comprueba la
   media (`check_s3`), crea el superusuario si defines sus variables, siembra la demo y
   borra los refresh tokens caducados. Después arranca daphne, que entrena el modelo de
   recomendación en su propio proceso.

### Sin Blueprint
Crea un Web Service tipo **Docker**, deja el `Dockerfile` por defecto y añade las mismas
variables de entorno manualmente.

## 6. Post-deploy

```bash
# Crear superusuario (en un plan con Shell; en el gratuito lo hace el arranque, ver Notas)
python manage.py createsuperuser
```

Los datos de ejemplo y el índice de búsqueda no necesitan ningún paso: el arranque siembra los primeros
y entrena el segundo (ver Notas).

### Sesiones y mantenimiento

- `DEBUG` vale `False` si la variable no existe, y sin `SECRET_KEY` el servidor no arranca
  con `DEBUG=False`. En local, pon `DEBUG=True` en tu `.env`.
- El registro del servidor nombra cada cuenta por su número («usuario 12», «user 12»). Para
  saber de quién es, abre `/admin/users/user/12/change/`. Si un error trae un correo, como el
  de un envío rechazado, sale `[correo]` en su lugar (`core/log_format.py`).
- Los límites de peticiones (`docs/FRONTEND_API_SPEC.md`, sección 12) se cuentan en la memoria
  del proceso mientras `USE_REDIS=False`: un reinicio los pone a cero, y con varios procesos
  cada uno llevaría su propio contador. Los de entrar, registrarse y pedir otra contraseña
  tienen su propia caché (`account_limits` en `core/settings.py`).
- Los límites por dirección IP cuentan la que escribe Cloudflare, por donde pasa todo el tráfico
  de Render, en la cabecera `CF-Connecting-IP`; si no llega, la que lee REST framework. Para saber
  si llega, busca `Limits by address` en el registro: la primera petición sin sesión después de
  cada arranque deja una línea que lo dice, sin escribir la dirección (`core/throttles.py`).
- Los refresh tokens quedan registrados en las tablas de `token_blacklist` (cada login
  crea uno; cada refresh, logout o cambio de contraseña los revoca). Para que no crezcan
  sin límite, el arranque (`entrypoint.sh`) borra los ya caducados con
  `python manage.py flushexpiredtokens`. En el plan gratuito de Render no hay Shell para
  lanzarlo a mano; en un plan con Shell también puedes hacerlo.
- Las conversaciones con el agente que llevan 30 días sin mensajes se borran en el mismo
  arranque, con `python manage.py purge_agent_conversations` (`docs/AGENT_MEMORY.md`).
- Las trazas de la IA se guardan 14 días y las borra también el arranque, con
  `python manage.py purge_ai_traces`. No llevan ningún texto y vienen encendidas:
  `AI_TRACES=False` las apaga (`docs/AI_TRACES.md`).

## Variables de entorno

Ver `.env.example` para la lista completa y comentada. Mínimas en producción:

```
SECRET_KEY=...            # generado
DEBUG=False
ALLOWED_HOSTS=tu-app.onrender.com
CSRF_TRUSTED_ORIGINS=https://tu-app.onrender.com
CORS_ALLOWED_ORIGINS=https://tu-frontend.com
DATABASE_URL=postgresql://postgres.<ref>:...@aws-<n>-<región>.pooler.supabase.com:5432/postgres  # Session pooler (sección 1)
REDIS_URL=redis://...     # o inyectado por Render
USE_S3=True               # media en Supabase Storage (sección 3)
AWS_ACCESS_KEY_ID=...     # claves S3 de Supabase Storage
AWS_SECRET_ACCESS_KEY=...
AWS_STORAGE_BUCKET_NAME=findmyworker
AWS_S3_REGION_NAME=...    # región de la página S3 de Supabase
AWS_S3_ENDPOINT_URL=https://<ref>.storage.supabase.co/storage/v1/s3
FRONTEND_URL=https://tu-frontend.com
EMAIL_BACKEND=anymail.backends.resend.EmailBackend  # API del proveedor (sección 4)
ANYMAIL_RESEND_API_KEY=...
DEFAULT_FROM_EMAIL=FindMyWorker <onboarding@resend.dev>  # sin dominio verificado (sección 4)
```

Las preguntas con fuentes (IA-13) también funcionan sin variables nuevas, buscando solo por
palabras. Para añadir los vectores, la cuenta y la clave de Cloudflare Workers AI (ver
`docs/KNOWLEDGE_RAG.md`, «Encender los vectores»):

```
CLOUDFLARE_ACCOUNT_ID=...
CLOUDFLARE_API_TOKEN=...
```

La respuesta redactada con citas está apagada. Usa `LLM_API_KEY`, la misma clave de Groq que
«Cuéntame qué pasa», y se enciende con (ver `docs/KNOWLEDGE_RAG.md`, «Encender la redacción»):

```
KNOWLEDGE_ANSWERS=True
# Opcionales: KNOWLEDGE_DAILY_REQUEST_LIMIT=40, KNOWLEDGE_REVIEW=False (las enseña sin que otro modelo las revise)
```

«¿Qué acordamos?» (IA-05) funciona sin variables nuevas: los chats los leen unas reglas, sin salir del
servidor. Para que los lea un modelo, con la misma clave (ver `docs/CHAT_AGREEMENTS.md`, «Encender el
modelo»):

```
CHAT_AGREEMENTS=True
# Opcional: CHAT_AGREEMENTS_DAILY_REQUEST_LIMIT=40   # con 0, siempre las reglas
```

Encendido, el texto del chat sale hacia Groq con los datos personales que se reconocen tapados. Decídelo
antes de ponerlo en producción.

«Cuéntame qué pasa» (IA-02) funciona sin variables nuevas: con `LLM_PROVIDER=simulated`
(el valor por defecto) contestan las respuestas grabadas y las reglas, sin red. Para el
modelo real, en el panel de Render (ver `docs/PROBLEM_INTAKE.md`):

```
LLM_PROVIDER=openai
LLM_API_KEY=...           # clave de Groq (console.groq.com); activar allí «Zero Data Retention»
# Opcionales: LLM_MODEL=openai/gpt-oss-20b, LLM_DAILY_REQUEST_LIMIT=90
```

Con esa clave contestan también los modelos de respaldo de la pasarela (IA-12), sin
variables nuevas. `LLM_FALLBACKS=` (vacía) los quita (ver `docs/AI_GATEWAY.md`).

El agente que propone a quién contratar (IA-04) nace apagado: sin su variable, sus direcciones
contestan 404, menos `GET /api/agent/`, que dice que no está disponible. Para encenderlo:

```
HIRING_AGENT_ENABLED=True
# Opcionales, con su valor por defecto:
# HIRING_AGENT_DAILY_REQUEST_LIMIT=40       # peticiones de LLM_MODEL en 24 horas con las que el agente para
# HIRING_AGENT_DAILY_TURNS_PER_PERSON=8     # mensajes de una cuenta que contesta el modelo en 24 horas
```

- Usa el modelo y la clave de «Cuéntame qué pasa», y gasta su misma cuota. Con
  `LLM_PROVIDER=simulated`, o sin clave, contestan las reglas, sin red.
- Para que nunca gaste cuota, `HIRING_AGENT_DAILY_REQUEST_LIMIT=0`: siempre contestan las reglas.
- La cuenta de cliente de la demo la comparten todos los visitantes, así que sus 8 mensajes al día con
  el modelo también. Si la demo es lo que más se usa, sube ese número: el tope de 40 sigue.
- Apagarlo no borra nada. Las conversaciones se borran solas tras 30 días sin mensajes.

El reparto de la cuota y lo que falta por comprobar, en `docs/AGENT_API.md`.

## Notas

- **HTTPS detrás de proxy:** en producción se activa `SECURE_PROXY_SSL_HEADER`, así que
  `SECURE_SSL_REDIRECT` no entra en bucle. Si tu proxy no envía `X-Forwarded-Proto`,
  pon `SECURE_SSL_REDIRECT=False`.
- **GeoDjango:** la imagen instala GDAL/GEOS/PROJ; no necesitas configurar rutas de
  librerías manualmente en Debian bookworm.
- **WebSockets:** daphne sirve `ws://.../ws/chat/{order_id}/?token=<jwt>` en el mismo
  puerto que la API.
- **Plan gratuito de Render, sin Shell:** el arranque (`entrypoint.sh`) ya crea el
  superusuario si defines `DJANGO_SUPERUSER_EMAIL` y `DJANGO_SUPERUSER_PASSWORD` y siembra
  la demo, y daphne entrena el modelo al arrancar. La siembra crea las cuentas de ejemplo
  que falten (las cinco del inicio de sesión y las diecisiete de `users/demo_people.py`, con las que
  nadie puede entrar) y, si no hay nada que restaurar, solo hace una consulta. Todas llevan
  `is_demo`: así se filtran en el admin de Django. Para reiniciar los datos de la demo,
  pon en `SEED_DEMO_RESET` la fecha de hoy (`AAAA-MM-DD`, hora de Colombia) y vuelve a
  desplegar. Se reinicia una sola vez: solo ese día y solo si los datos de la demo son
  de antes de esa fecha. Los arranques siguientes, también al despertar, la dejan como
  está, y pasado ese día la variable se ignora. Antes se reiniciaba en cada arranque de
  ese día: en el registro de Render del 2026-12-18, la siembra pasó de 1 s a unos 30 s
  en cada despertar. Para un segundo
  reinicio el mismo día, pon también la hora (`AAAA-MM-DDTHH:MM`): se reinicia en el
  primer arranque desde esa hora.
- **Arranque en frío:** el plan gratuito duerme el servicio tras 15 minutos sin
  visitas, y al despertar repite el arranque entero. Con 0,1 CPU, cada
  `python manage.py` tardaba unos 20 s solo en cargar Django (log del 2026-12-08). Por
  eso los estáticos se recogen al construir la imagen (si una imagen no los trae, el
  arranque los recoge) y los pasos opcionales comparten un proceso de Django
  (`python manage.py boot_tasks`). Además, ni `migrate` ni `boot_tasks` cargan el
  motor de recomendación, que importa scikit-learn y casi duplicaba lo que tarda en
  arrancar cada uno: `users.services` lo importa la primera vez que alguien lo pide, y
  `migrate` corre con `--skip-checks`, porque las comprobaciones de Django importan
  las vistas y, con ellas, el motor. Esas comprobaciones siguen corriendo en el CI
  (`manage.py test`). Solo daphne lo carga, porque entrena el modelo al arrancar.
- **Límite de tiempo en el arranque:** Render cancela el despliegue si el arranque no
  abre un puerto en 15 minutos, así que cada paso opcional tiene un límite: la
  comprobación del bucket 90 s, el superusuario 60 s, la demo 4 min, la base de
  conocimiento 60 s, la limpieza de tokens 60 s, la de conversaciones viejas con el
  agente 30 s, la de trazas viejas 30 s y la de las fotos ya guardadas, que solo corre el
  día que se pide (sección 3), 4 min. Si uno se pasa, se corta, el log lo dice con
  `WARN: stopped after <límite>` y los siguientes corren igual. Python no puede cortar
  un paso que espera dentro de código en C (una consulta a la base que no contesta),
  así que el proceso entero tiene además un límite de 10 min: si se agota, el log lo
  dice y el servidor arranca igual. `migrate` (y `collectstatic`, si la imagen no trae
  los estáticos) no tiene límite: sin él el servidor no debe arrancar.
- **La imagen no lleva todo el repositorio:** `.dockerignore` deja carpetas fuera y solo se
  instala `requirements.txt`. Si la app importa algo que no está, las pruebas pasan, pero en
  producción fallan todas las páginas, también `/admin/login/`, con la que Render comprueba
  el servidor: a los 15 minutos cancela el despliegue y sigue la versión anterior. Pasó el
  2026-12-23 con `mcp_server/` (`93a98f3`). Por eso el CI construye la misma imagen y carga
  la app dentro (job «Production image»).
