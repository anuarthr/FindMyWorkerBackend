# FindMyWorker - Frontend API Documentation

Esta es la documentación completa de la API REST para su uso en el frontend. Incluye todos los endpoints disponibles, estructuras de datos, ejemplos de uso, y códigos de error.

**Base URL:** `http://localhost:8000` (desarrollo) | `https://findmyworker-backend.onrender.com` (producción)

**Última actualización:** 2026-12-29 (rutas y sección 5.8)

---

## 📑 Tabla de Contenidos

[Rutas](#rutas): la lista completa, con quién puede llamar a cada una.

1. [Autenticación](#1-autenticación)
2. [Usuarios](#2-usuarios)
3. [Trabajadores](#3-trabajadores)
4. [Portafolio Visual](#4-portafolio-visual)
5. [Sistema de Recomendación IA](#5-sistema-de-recomendación-ia)
6. [Órdenes de Servicio](#6-órdenes-de-servicio)
7. [Registro de Horas](#7-registro-de-horas)
8. [Mensajería](#8-mensajería)
9. [Reseñas](#9-reseñas)
10. [WebSockets (Chat en Tiempo Real)](#10-websockets)
11. [Códigos de Error](#11-códigos-de-error)
12. [Rate Limiting](#12-rate-limiting)
13. [Paginación](#13-paginación)
14. [Notas Importantes](#14-notas-importantes)
15. [Contacto y Soporte](#15-contacto-y-soporte)

---

## Rutas

Todas las de la API y quién puede llamarlas. `core/test_api_index_doc.py` compara esta tabla con el código: una ruta nueva necesita su fila.

| Ruta | Métodos | Qué hace | Quién | Dónde se explica |
|---|---|---|---|---|
| `/api/auth/register/` | POST | Crea una cuenta | cualquiera | [1.1](#11-registro-de-usuario) |
| `/api/auth/login/` | POST | Entra y da los dos tokens | cualquiera | [1.2](#12-login-obtener-token) |
| `/api/auth/refresh/` | POST | Cambia el token de refresco por dos tokens nuevos; el anterior deja de valer | cualquiera | [1.3](#13-refresh-token) |
| `/api/auth/logout/` | POST | Cierra la sesión: el token de refresco deja de valer | cualquiera | [1.3.1](#131-cerrar-sesión) |
| `/api/auth/change-password/` | POST | Cambia la contraseña | con sesión | [1.4](#14-cambiar-contraseña) |
| `/api/auth/password-reset/` | POST | Pide el enlace para poner otra contraseña | cualquiera | [1.5](#15-solicitar-reset-de-contraseña) |
| `/api/auth/password-reset-confirm/` | POST | Pone la contraseña nueva con ese enlace | cualquiera | [1.6](#16-confirmar-reset-de-contraseña) |
| `/api/users/me/` | GET, PUT, PATCH | La cuenta propia | con sesión | [2.1](#21-obtener-perfil-actual) y [2.2](#22-actualizar-perfil) |
| `/api/workers/me/` | GET, PUT, PATCH | El perfil de trabajador propio | trabajador | [2.3](#23-perfil-de-trabajador) |
| `/api/workers/` | GET | Lista y filtra trabajadores | con sesión | [3.1](#31-listar-trabajadores) |
| `/api/workers/{pk}/` | GET | Un trabajador | con sesión | [3.2](#32-detalle-de-trabajador) |
| `/api/users/workers/portfolio/` | GET, POST | Los trabajos del portafolio propio | trabajador; a los demás, GET les da una lista vacía | [4.1](#41-crear-item-de-portafolio) y [4.2](#42-listar-portfolio-propio) |
| `/api/users/workers/portfolio/{pk}/` | GET, PUT, PATCH, DELETE | Un trabajo del portafolio | leer, cualquiera; lo demás, quien lo subió o un administrador | [4.4](#44-actualizar-item-de-portafolio) y [4.5](#45-eliminar-item-de-portafolio) |
| `/api/users/workers/{worker_id}/portfolio/` | GET | El portafolio de un trabajador | cualquiera | [4.3](#43-ver-portfolio-público-de-trabajador) |
| `/api/orders/workers/me/completed-without-portfolio/` | GET | Órdenes terminadas que no están en el portafolio | trabajador | [4.6](#46-obtener-órdenes-completadas-sin-portfolio) |
| `/api/users/workers/recommend/` | POST | Busca y ordena trabajadores | cualquiera | [5.1](#51-búsqueda-semántica) |
| `/api/users/workers/recommend/{log_id}/click/` | POST | Apunta el clic en un resultado | quien buscó | [5.4](#54-registrar-un-clic-en-un-resultado) |
| `/api/users/workers/recommendation-health/` | GET | Estado del índice de búsqueda | con sesión | [5.2](#52-health-check-del-sistema-ia) |
| `/api/users/workers/recommendation-analytics/` | GET | Uso y clics de la búsqueda | administrador | [5.3](#53-analytics-solo-admins) |
| `/api/intake/` | GET, POST | «Cuéntame qué pasa»: de una descripción a oficio, urgencia y palabras para buscar. GET da ejemplos | con sesión | [5.5](#55-cuéntame-qué-pasa-ia-02) |
| `/api/agent/` | GET | Si el asistente para contratar está encendido | con sesión | [5.7](#57-el-agente-que-propone-a-quién-contratar-ia-04) |
| `/api/agent/conversations/` | POST | Empieza una conversación con él | con sesión | [5.7](#57-el-agente-que-propone-a-quién-contratar-ia-04) |
| `/api/agent/conversations/{conversation_id}/` | GET, DELETE | La lee o la borra | quien la empezó | [5.7](#57-el-agente-que-propone-a-quién-contratar-ia-04) |
| `/api/agent/conversations/{conversation_id}/messages/` | POST | Manda un mensaje y devuelve la respuesta | quien la empezó | [5.7](#57-el-agente-que-propone-a-quién-contratar-ia-04) |
| `/api/knowledge/` | POST | Una pregunta: pasajes con su enlace, o que no hay nada | con sesión | [KNOWLEDGE_RAG.md](KNOWLEDGE_RAG.md#el-endpoint) |
| `/api/knowledge/answer/` | GET, POST | Lo mismo, redactado por un modelo con citas. GET dice si está encendido | con sesión | [KNOWLEDGE_RAG.md](KNOWLEDGE_RAG.md#la-respuesta-redactada) |
| `/api/orders/` | POST | Pide un servicio | con sesión | [6.1](#61-crear-orden) |
| `/api/orders/list/` | GET | Las órdenes propias | con sesión | [6.2](#62-listar-órdenes) |
| `/api/orders/{pk}/` | GET | Una orden | quienes están en la orden | [6.3](#63-detalle-de-orden) |
| `/api/orders/{pk}/status/` | PUT, PATCH | Acepta, paga, termina o cancela | quienes están en la orden | [6.4](#64-actualizar-estado) |
| `/api/orders/{pk}/price-summary/` | GET | Horas y precio | quienes están en la orden | [6.5](#65-resumen-de-precio) |
| `/api/orders/workers/me/metrics/` | GET | Trabajos, ingresos y calificación propios | trabajador | `orders/views/order_views.py` |
| `/api/orders/{order_pk}/work-hours/` | GET, POST | Las horas de una orden. Las registra el trabajador | quienes están en la orden | [7.1](#71-listar-horas-de-una-orden) y [7.2](#72-registrar-horas) |
| `/api/orders/{order_pk}/work-hours/{pk}/` | GET, PATCH, DELETE | Un registro. Lo corrige o lo borra el trabajador, antes de que lo aprueben | quienes están en la orden | [7.4](#74-corregir-o-borrar-horas) |
| `/api/orders/{order_pk}/work-hours/{pk}/approve/` | POST | Aprueba un registro o retira la aprobación | el cliente de la orden | [7.3](#73-aprobar-horas) |
| `/api/orders/{pk}/messages/` | GET | Los mensajes del chat | quienes están en la orden | [8.1](#81-listar-mensajes-de-orden) |
| `/api/orders/chat/unread/` | GET | Mensajes sin leer, en total y por orden | con sesión | `orders/views/message_views.py` |
| `/api/orders/{pk}/chat/mark-read/` | POST | Marca como leídos los del chat | quienes están en la orden | `orders/views/message_views.py` |
| `/api/orders/{pk}/agreements/` | GET, POST | «¿Qué acordamos?»: el precio, el día, la hora y los materiales acordados en el chat. GET dice si lo lee un modelo | quienes están en la orden | [8.3](#83-qué-acordamos-ia-05) |
| `/api/orders/{order_id}/review/` | GET, POST | La reseña de una orden. La escribe el cliente | quienes están en la orden | [9.1](#91-crear-reseña) y [9.3](#93-obtener-reseña-de-orden) |
| `/api/orders/workers/{worker_id}/reviews/` | GET | Las reseñas de un trabajador | con sesión | [9.2](#92-listar-reseñas-de-trabajador) |
| `/api/reviews/` | GET | Lo mismo, con el trabajador en `?worker=` | con sesión | [9.4](#94-reseñas-de-un-trabajador-con-worker) |
| `/api/users/admin/dashboard/` | GET | Usuarios, órdenes e ingresos | administrador | `users/views/admin_views.py` |
| `/api/admin/workers/` | GET | Todos los trabajadores, con su contacto y su punto exacto, también los de cuentas desactivadas | administrador | `users/views/user_views.py` |
| `/api/admin/workers/pending/` | GET | Los que esperan verificación | administrador | `users/views/user_views.py` |
| `/api/admin/workers/{pk}/` | GET | Uno de ellos | administrador | `users/views/user_views.py` |
| `/api/admin/workers/{pk}/approve/` | POST | Lo verifica | administrador | `users/views/user_views.py` |
| `/api/admin/ai-quality/` | GET | Calidad de la IA: quién contestó, tiempos, tokens y clics | administrador | [5.6](#56-panel-de-calidad-de-la-ia-solo-admins-ia-11) |
| `/api/admin/ai-gateway/` | GET | Estado, cuota, errores y latencia de cada modelo | administrador | [AI_GATEWAY.md](AI_GATEWAY.md#el-panel) |
| `/api/admin/ai-traces/` | GET | Las últimas respuestas de la IA | administrador | [AI_TRACES.md](AI_TRACES.md#la-api) |
| `/api/admin/ai-traces/{pk}/` | GET | Una respuesta, paso a paso | administrador | [AI_TRACES.md](AI_TRACES.md#la-api) |
| `/api/admin/metrics/ai-evaluations/` | GET | Lo que se midió de cada función de IA, con su línea base | administrador | [5.8](#58-evaluaciones-de-la-ia-solo-admins) |

Además, `GET /api/health/` dice a cualquiera si el servidor y la base de datos responden, y el chat va por el WebSocket `/ws/chat/{order_id}/` ([10.1](#101-conectar-a-chat-de-orden)).

---

## 1. Autenticación

Todos los endpoints (excepto los marcados como públicos) requieren autenticación JWT.

### 1.1 Registro de Usuario

```http
POST /api/auth/register/
```

**Request Body:**

```json
{
  "email": "usuario@example.com",
  "password": "contraseña_segura",
  "first_name": "Juan",
  "last_name": "Pérez",
  "role": "CLIENT"  // "CLIENT" | "WORKER"
}
```

**Response (201 Created):**

```json
{
  "email": "usuario@example.com",
  "first_name": "Juan",
  "last_name": "Pérez",
  "role": "CLIENT",
  "worker_profile": null  // ID del perfil si role=WORKER
}
```

Tiene un límite por dirección IP, que cuenta también los registros rechazados (sección 12).

---

### 1.2 Login (Obtener Token)

```http
POST /api/auth/login/
```

**Request Body:**

```json
{
  "email": "usuario@example.com",
  "password": "contraseña"
}
```

**Response (200 OK):**

```json
{
  "access": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "refresh": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
}
```

**Uso del Token:**

```javascript
fetch('/api/users/me/', {
  headers: {
    'Authorization': `Bearer ${accessToken}`,
    'Content-Type': 'application/json'
  }
});
```

**Errores:**

- **401 Unauthorized** - Correo o contraseña equivocados, o cuenta desactivada: es el mismo
  mensaje en los tres casos.
- **429 Too Many Requests** - Demasiadas contraseñas equivocadas para ese correo (sección 12).
  Mientras dura no se comprueba la contraseña, así que la buena tampoco entra. Termina con el
  tiempo que dice `Retry-After`, o antes si la persona elige otra contraseña con el enlace que
  recibe por correo (1.5 y 1.6). Responde igual exista o no la cuenta.

Entrar bien no cuenta para ese límite, y las cuentas de demostración no lo tienen: su
contraseña es pública y las comparten muchos visitantes.

---

### 1.3 Refresh Token

```http
POST /api/auth/refresh/
```

**Request Body:**

```json
{
  "refresh": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
}
```

**Response (200 OK):**

```json
{
  "access": "nuevo_access_token...",
  "refresh": "nuevo_refresh_token..."
}
```

**Notas:**

- El refresh rota: cada respuesta trae uno nuevo y el anterior queda en la lista negra
  (reutilizarlo responde 401). Guarda siempre el `refresh` nuevo.
- Cambiar o recuperar la contraseña revoca todos los refresh tokens de la cuenta: las
  sesiones abiertas tendrán que iniciar sesión de nuevo cuando caduque su access token.

---

### 1.3.1 Cerrar sesión

```http
POST /api/auth/logout/
```

**Request Body:**

```json
{
  "refresh": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
}
```

**Response (200 OK):** `{}`. El refresh token queda en la lista negra y ya no renueva la
sesión. Con un token inválido o ya revocado responde 401: el frontend puede ignorarlo y
borrar la sesión local igual.

---

### 1.4 Cambiar Contraseña

```http
POST /api/auth/change-password/
```

**Headers:** `Authorization: Bearer {token}` (requiere autenticación)

**Request Body:**

```json
{
  "old_password": "contraseña_actual",
  "new_password": "nueva_contraseña_segura",
  "confirm_password": "nueva_contraseña_segura"
}
```

**Response (200 OK):**

```json
{
  "detail": "Contraseña actualizada exitosamente."
}
```

**Errores comunes:**

- **400 Bad Request** - Contraseña actual incorrecta:

  ```json
  {
    "old_password": ["La contraseña actual es incorrecta."]
  }
  ```
- **400 Bad Request** - Contraseñas no coinciden:

  ```json
  {
    "confirm_password": ["Las contraseñas no coinciden."]
  }
  ```
- **400 Bad Request** - Nueva contraseña igual a la actual:

  ```json
  {
    "new_password": ["La nueva contraseña debe ser diferente a la actual."]
  }
  ```
- **400 Bad Request** - Contraseña muy corta:

  ```json
  {
    "new_password": ["Ensure this field has at least 8 characters."]
  }
  ```

---

### 1.5 Solicitar Reset de Contraseña

```http
POST /api/auth/password-reset/
```

**Público** - No requiere autenticación

**Request Body:**

```json
{
  "email": "usuario@example.com"
}
```

**Response (200 OK):**

```json
{
  "detail": "Si el email existe, recibirás instrucciones para resetear tu contraseña."
}
```

**Notas importantes:**

- Siempre responde 200 con el mismo cuerpo, exista o no el email.
- Si la cuenta existe y está activa, se envía un correo (en el idioma de `Accept-Language`,
  español o inglés) con el enlace `{FRONTEND_URL}/reset-password?uid=...&token=...`.
- El token nunca viaja en la respuesta. En local (`DEBUG=True`) el correo se imprime en la
  consola del backend.
- Tiene dos límites, uno por dirección IP y otro por correo de destino (sección 12). El 429
  también es el mismo exista o no el email.
- Las cuentas de demostración no reciben el correo, y la respuesta es la misma.

---

### 1.6 Confirmar Reset de Contraseña

```http
POST /api/auth/password-reset-confirm/
```

**Público** - No requiere autenticación

**Request Body:**

```json
{
  "uid": "uid_del_enlace",
  "token": "token_del_enlace",
  "new_password": "nueva_contraseña_segura",
  "confirm_password": "nueva_contraseña_segura"
}
```

`uid` y `token` son los parámetros de la URL que llega por correo
(`/reset-password?uid=...&token=...`).

**Response (200 OK):**

```json
{
  "detail": "Contraseña restablecida exitosamente."
}
```

**Errores comunes:**

- **400 Bad Request** - Enlace (uid o token) inválido o expirado:

  ```json
  {
    "detail": "Token inválido o expirado."
  }
  ```
- **400 Bad Request** - Contraseñas no coinciden:

  ```json
  {
    "confirm_password": ["Las contraseñas no coinciden."]
  }
  ```
- **400 Bad Request** - Contraseña débil (validadores de Django: muy común, solo números,
  parecida al email, menos de 8 caracteres):

  ```json
  {
    "new_password": ["Esta contraseña es demasiado común."]
  }
  ```

**Notas:**

- El token solo es válido una vez: deja de servir en cuanto cambia la contraseña
- Vence a la hora de enviarse (`PASSWORD_RESET_TIMEOUT`)
- Usuarios desactivados y cuentas de demostración no pueden resetear contraseña
- Tiene un límite por dirección IP (sección 12)

---

## 2. Usuarios

### 2.1 Obtener Perfil Actual

```http
GET /api/users/me/
```

**Headers:** `Authorization: Bearer {token}`

**Response (200 OK):**

```json
{
  "id": 1,
  "email": "usuario@example.com",
  "first_name": "Juan",
  "last_name": "Pérez",
  "role": "CLIENT",
  "avatar": "http://example.com/media/avatars/b1c0a926ea4d487bb6c28f6466d75ef6.jpg",
  "phone_number": "+52 333 123 4567",
  "address": "Calle Principal 123",
  "city": "Guadalajara",
  "state": "Jalisco",
  "country": "México",
  "postal_code": "44100",
  "is_demo": false
}
```

**Nuevos campos de contacto (todos opcionales):**

- `phone_number` (string): Número de teléfono
- `address` (string): Dirección física
- `city` (string): Ciudad
- `state` (string): Estado/Provincia
- `country` (string): País (default: "México")
- `postal_code` (string): Código postal

`is_demo` (solo lectura) dice que la cuenta es inventada y sirve de ejemplo. Va en todo objeto `user`,
también en el de cada trabajador: la web puede avisar de que ese perfil no es de una persona real.

---

### 2.2 Actualizar Perfil

```http
PUT /api/users/me/
PATCH /api/users/me/
```

**Headers:** `Authorization: Bearer {token}`

**Request Body (PATCH ejemplo):**

```json
{
  "first_name": "Juan Carlos",
  "last_name": "Pérez López",
  "phone_number": "+52 333 123 4567",
  "address": "Calle Principal 123, Apt 5B",
  "city": "Guadalajara",
  "state": "Jalisco",
  "country": "México",
  "postal_code": "44100"
}
```

**Response (200 OK):** Mismo formato que GET

**Campos de solo lectura (no se pueden modificar):**

- `id`
- `email`
- `role`

**Notas:**

- Todos los campos de contacto son opcionales
- Puedes actualizar solo los campos que necesites con PATCH
- El avatar se puede subir como archivo multipart/form-data: JPG, PNG o WEBP de hasta 5 MB, igual que las fotos del portafolio (ver 4.7)

---

### 2.3 Perfil de Trabajador

```http
GET /api/workers/me/
PUT /api/workers/me/
```

**Headers:** `Authorization: Bearer {token}` (solo usuarios con role=WORKER)

**GET Response:**

```json
{
  "id": 5,
  "user": {
    "id": 1,
    "email": "trabajador@example.com",
    "first_name": "María",
    "last_name": "González",
    "role": "WORKER",
    "avatar": null
  },
  "profession": "PLUMBER",
  "bio": "Plomera con 8 años de experiencia...",
  "years_experience": 8,
  "hourly_rate": "350.00",
  "is_verified": true,
  "average_rating": 4.7,
  "latitude": -12.046373,
  "longitude": -77.042754
}
```

**PUT Request:**

```json
{
  "profession": "ELECTRICIAN",
  "bio": "Nueva biografía...",
  "years_experience": 10,
  "hourly_rate": "400.00",
  "latitude": -12.046373,
  "longitude": -77.042754
}
```

`latitude` y `longitude` son aquí el punto exacto. Las demás cuentas reciben la zona (3.1).

**Profesiones disponibles:**

- `PLUMBER` - Plomería
- `ELECTRICIAN` - Electricista
- `CARPENTER` - Carpintería
- `PAINTER` - Pintura
- `MASON` - Albañilería
- `PAINTER` - Pintura
- `CARPENTER` - Carpintería
- `OTHER` - Otro

---

## 3. Trabajadores

### 3.1 Listar Trabajadores

```http
GET /api/workers/
```

**Requiere autenticación:** ✅ (Cualquier rol)

**Query Parameters:**

- `search` (string): Cada palabra se busca en el nombre, el apellido, el oficio (en español o en inglés) y la biografía, y tienen que encontrarse todas, salvo las de enlace (`de`, `un`). Vale a medio escribir, sin tildes y, para el oficio, en plural: `plom`, `albanil`, `plumbers`
- `profession` (string): Filtrar por profesión (PLUMBER, ELECTRICIAN, etc.)
- `min_rating` (float): Rating mínimo (0-5)
- `lat`, `lng` (float) y `radius` (float, en km; 10 si no se manda): Solo quienes están a esa distancia o menos. Sin `ordering`, primero los verificados y, entre ellos, los más cercanos
- `page` (int): Número de página. Van de diez en diez, y quienes empatan salen siempre en el mismo orden, así que dos páginas no repiten a nadie

**Ejemplo:**

```
GET /api/workers/?profession=PLUMBER&min_rating=4.0&page=1
```

La lista no trae porcentaje de coincidencia, tampoco con `search`: el único es el `recommendation_score` de la búsqueda semántica (5.1).

De cada trabajador, `user` trae `id`, `first_name`, `last_name`, `role`, `avatar`, `city`, `state`, `country` e `is_demo`, aquí, en la ficha (3.2) y en la búsqueda (5.1). El correo, el teléfono, la dirección y el código postal solo los reciben su dueño (`/api/workers/me/` y `/api/users/me/`) y los administradores (`/api/admin/workers/`).

`latitude` y `longitude` dicen la zona del trabajador, no el punto que marcó: son las de un lugar fijo de su celda del mapa, que mide unos 550 m de lado, y quedan a menos de 600 m del punto. De ese mismo lugar salen `radius`, el orden por cercanía y `distance_km` (5.1). El punto exacto lo reciben su dueño (`/api/workers/me/`) y los administradores (`/api/admin/workers/`). Sugerencia para la interfaz: decir junto al mapa que cada pin marca una zona.

**Response (200 OK):**

```json
{
  "count": 45,
  "next": "http://api.../workers/?page=2",
  "previous": null,
  "results": [
    {
      "id": 1,
      "user": {
        "first_name": "Juan",
        "last_name": "Pérez",
        "avatar": null
      },
      "profession": "PLUMBER",
      "bio": "Plomero certificado...",
      "years_experience": 5,
      "hourly_rate": "300.00",
      "average_rating": 4.5,
      "latitude": -12.046373,
      "longitude": -77.042754
    }
  ]
}
```

---

### 3.2 Detalle de Trabajador

```http
GET /api/workers/{id}/
```

**Requiere autenticación:** ✅ (Cualquier rol)

**Response (200 OK):** Mismo formato que item en lista

---

## 4. Portafolio Visual

Sistema de gestión de portafolio fotográfico para trabajadores. Permite subir imágenes de proyectos con compresión automática, validación de formatos y almacenamiento optimizado. **NUEVO:** Soporta asociación con órdenes completadas de la plataforma para verificación de trabajos.

### 4.1 Crear Item de Portafolio

```http
POST /api/users/workers/portfolio/
```

**Requiere autenticación:** ✅ (Solo rol WORKER)

**Content-Type:** `multipart/form-data`

**Request Body (Form Data):**

| Campo           | Tipo    | Requerido | Descripción                                                    |
| --------------- | ------- | --------- | --------------------------------------------------------------- |
| `title`       | string  | ✅        | Título del proyecto (max 255 caracteres)                       |
| `description` | string  | ❌        | Descripción detallada del proyecto                             |
| `image`       | file    | ✅        | Imagen del proyecto (max 5MB, JPG/PNG/WEBP)                     |
| `order`       | integer | ❌        | ID de orden completada (solo órdenes COMPLETED del trabajador) |

**Ejemplo con JavaScript (Fetch):**

```javascript
// Opción 1: Trabajo externo (sin asociar orden)
const formData = new FormData();
formData.append('title', 'Remodelación de Cocina');
formData.append('description', 'Proyecto completo de remodelación con instalación de muebles y acabados');
formData.append('image', fileInput.files[0]);

// Opción 2: Trabajo de la plataforma (con orden asociada)
// formData.append('order', orderId); // ID de orden COMPLETED

fetch('http://localhost:8000/api/users/workers/portfolio/', {
  method: 'POST',
  headers: {
    'Authorization': `Bearer ${accessToken}`
  },
  body: formData
})
.then(res => res.json())
.then(data => console.log(data));
```

**Response (201 Created):**

```json
// Trabajo externo (sin orden asociada)
{
  "id": 1,
  "title": "Remodelación de Cocina",
  "description": "Proyecto completo de remodelación con instalación de muebles y acabados",
  "image": "/media/portfolio/worker_12/178de8eb165247f8a3174b7256ffc89a.jpg",
  "image_url": "http://localhost:8000/media/portfolio/worker_12/178de8eb165247f8a3174b7256ffc89a.jpg",
  "order": null,
  "is_external_work": true,
  "order_info": null,
  "created_at": "2026-02-10T15:30:00Z"
}

// Trabajo de la plataforma (con orden asociada) - ¡VERIFICADO! ✓
{
  "id": 2,
  "title": "Reparación de Tubería",
  "description": "Trabajo completado para cliente de la plataforma",
  "image_url": "http://localhost:8000/media/portfolio/worker_12/59932ec64b8e4a1d8657c6732766a8e9.jpg",
  "order": 45,
  "is_external_work": false,
  "order_info": {
    "id": 45,
    "client_name": "María García",
    "description": "Reparación urgente de fuga en baño",
    "status": "COMPLETED",
    "updated_at": "2026-02-09T18:30:00Z"
  },
  "created_at": "2026-02-10T15:30:00Z"
}
```

**Validaciones:**

- ✅ Título no vacío (sin solo espacios)
- ✅ Imagen máximo 5MB
- ✅ Formatos permitidos: JPG, PNG, WEBP. Cuenta el contenido del fichero, no solo su extensión
- ✅ Compresión automática si width > 1600px
- ✅ Solo rol WORKER puede crear
- ✅ Orden (si provista) debe estar COMPLETED
- ✅ Orden (si provista) debe pertenecer al trabajador
- ✅ `is_external_work` se auto-establece (false si hay orden, true si no)

**Errores comunes:**

```json
// 400 - Título vacío
{
  "title": ["El título no puede estar vacío o contener solo espacios."]
}

// 400 - Imagen muy grande
{
  "image": ["La imagen supera el límite de 5 MB."]
}

// 400 - Fichero dañado o en otro formato (si la extensión tampoco vale, la lista trae más mensajes)
{
  "image": ["El archivo no es una foto JPG, PNG o WEBP, o está dañado."]
}

// 400 - Orden no completada
{
  "order": ["Solo puedes asociar órdenes con estado COMPLETED."]
}

// 400 - Orden de otro trabajador
{
  "order": ["Solo puedes asociar tus propias órdenes."]
}

// 403 - Usuario no es WORKER
{
  "detail": "No tienes permiso para realizar esta acción."
}
```

---

### 4.2 Listar Portfolio Propio

```http
GET /api/users/workers/portfolio/
```

**Requiere autenticación:** ✅ (Solo rol WORKER)

**Response (200 OK):**

```json
[
  {
    "id": 1,
    "title": "Remodelación de Cocina",
    "description": "Proyecto completo de remodelación...",
    "image": "/media/portfolio/worker_12/178de8eb165247f8a3174b7256ffc89a.jpg",
    "image_url": "http://localhost:8000/media/portfolio/worker_12/178de8eb165247f8a3174b7256ffc89a.jpg",
    "order": null,
    "is_external_work": true,
    "order_info": null,
    "created_at": "2026-02-10T15:30:00Z"
  },
  {
    "id": 2,
    "title": "Instalación Eléctrica Residencial",
    "description": "Cableado completo para casa de 3 pisos...",
    "image_url": "http://localhost:8000/media/portfolio/worker_12/f27fd3fcf7334560b6a7275861fd2e3a.jpg",
    "order": 52,
    "is_external_work": false,
    "order_info": {
      "id": 52,
      "client_name": "Carlos Mendoza",
      "status": "COMPLETED"
    },
    "created_at": "2026-02-08T10:15:00Z"
  }
]
```

**Ordenamiento:** Por fecha de creación (más reciente primero)

---

### 4.3 Ver Portfolio Público de Trabajador

```http
GET /api/users/workers/{worker_id}/portfolio/
```

**Público:** ✅ (No requiere autenticación)

**Path Parameters:**

| Param         | Tipo    | Descripción         |
| ------------- | ------- | -------------------- |
| `worker_id` | integer | ID del WorkerProfile |

**Response (200 OK):** Mismo formato que 4.2

**Ejemplo:**

```javascript
// Ver portfolio del trabajador con ID 12
fetch('http://localhost:8000/api/users/workers/12/portfolio/')
  .then(res => res.json())
  .then(portfolio => {
    portfolio.forEach(item => {
      console.log(item.title, item.image_url);
    });
  });
```

---

### 4.4 Actualizar Item de Portafolio

```http
PATCH /api/users/workers/portfolio/{id}/
```

**Requiere autenticación:** ✅ (Solo dueño WORKER)

**Content-Type:** `multipart/form-data`

**Request Body (Form Data):** Todos los campos son opcionales

| Campo           | Tipo   | Descripción                         |
| --------------- | ------ | ------------------------------------ |
| `title`       | string | Nuevo título                        |
| `description` | string | Nueva descripción                   |
| `image`       | file   | Nueva imagen (reemplaza la anterior) |

**Response (200 OK):**

```json
{
  "id": 1,
  "title": "Remodelación Completa de Cocina Moderna",
  "description": "Proyecto completo de remodelación...",
  "image_url": "http://localhost:8000/media/portfolio/worker_12/178de8eb165247f8a3174b7256ffc89a.jpg",
  "created_at": "2026-02-10T15:30:00Z"
}
```

**Errores:**

```json
// 403 - No es el dueño
{
  "detail": "No tienes permiso para realizar esta acción."
}

// 404 - Item no existe
{
  "detail": "No encontrado."
}
```

---

### 4.5 Eliminar Item de Portafolio

```http
DELETE /api/users/workers/portfolio/{id}/
```

**Requiere autenticación:** ✅ (Solo dueño WORKER)

**Response (204 No Content):** Sin body

**Ejemplo:**

```javascript
fetch('http://localhost:8000/api/users/workers/portfolio/1/', {
  method: 'DELETE',
  headers: {
    'Authorization': `Bearer ${accessToken}`
  }
})
.then(res => {
  if (res.status === 204) {
    console.log('Item eliminado exitosamente');
  }
});
```

---

### 4.6 Obtener Órdenes Completadas Sin Portfolio

```http
GET /api/orders/workers/me/completed-without-portfolio/
```

**Requiere autenticación:** ✅ (Solo rol WORKER)

**Descripción:** Retorna las órdenes completadas del trabajador que aún no tienen un item de portfolio asociado. Útil para mostrar un dropdown/selector al crear portfolio.

**Response (200 OK):**

```json
[
  {
    "id": 45,
    "client_name": "María García",
    "description": "Reparación urgente de fuga en baño",
    "status": "COMPLETED",
    "updated_at": "2026-02-09T18:30:00Z"
  },
  {
    "id": 48,
    "client_name": "Pedro López",
    "description": "Instalación de sistema de riego",
    "status": "COMPLETED",
    "updated_at": "2026-02-07T14:20:00Z"
  }
]
```

**Ejemplo de uso (React):**

```javascript
function PortfolioUploadModal() {
  const [availableOrders, setAvailableOrders] = useState([]);
  const [selectedOrder, setSelectedOrder] = useState(null);

  useEffect(() => {
    // Cargar órdenes disponibles
    fetch('http://localhost:8000/api/orders/workers/me/completed-without-portfolio/', {
      headers: { 'Authorization': `Bearer ${token}` }
    })
    .then(res => res.json())
    .then(data => setAvailableOrders(data));
  }, []);

  const handleSubmit = () => {
    const formData = new FormData();
    formData.append('title', title);
    formData.append('description', description);
    formData.append('image', imageFile);
  
    // Asociar orden si se seleccionó (trabajo verificado)
    if (selectedOrder) {
      formData.append('order', selectedOrder.id);
    }
  
    // POST request...
  };

  return (
    <div>
      <input type="text" placeholder="Título" />
      <textarea placeholder="Descripción" />
      <input type="file" accept="image/*" />
    
      {/* Selector de orden (opcional) */}
      <select onChange={(e) => setSelectedOrder(availableOrders[e.target.value])}>
        <option value="">Trabajo externo (no verificado)</option>
        {availableOrders.map((order, idx) => (
          <option key={order.id} value={idx}>
            {order.client_name} - {order.description}
          </option>
        ))}
      </select>
    
      <button onClick={handleSubmit}>Subir</button>
    </div>
  );
}
```

**Filtros aplicados automáticamente:**

- ✅ Solo órdenes del trabajador autenticado
- ✅ Solo órdenes con estado `COMPLETED`
- ✅ Solo órdenes sin portfolio asociado
- 📅 Ordenadas por fecha de actualización (más recientes primero)

---

### 4.7 Notas de Implementación

**Compresión Automática** (igual en el portafolio, el avatar y las reseñas):

- Imágenes >1600px de ancho se redimensionan automáticamente
- Mantiene aspect ratio original
- Calidad: JPEG 80%, WebP 80%, PNG optimizado
- Se guarda derecha y solo con la imagen, sin EXIF ni XMP. Conserva el formato, la transparencia y el perfil de color; de una animación queda el primer cuadro
- El fichero recibe un nombre al azar: el que trae no se guarda
- Una foto se procesa una vez, al subirla: cambiar el título no la vuelve a guardar ni cambia su URL
- Con más de 14 megapíxeles responde `400`. A los JPEG de las cámaras no les afecta, porque se leen ya reducidos

**Storage:**

- **Desarrollo:** Archivos en `/media/portfolio/worker_{id}/`
- **Producción:** bucket de Supabase Storage (API compatible con S3). La API devuelve URLs
  absolutas, `https://<ref>.supabase.co/storage/v1/object/public/<bucket>/media/...`

**Permisos:**

- **POST:** Solo WORKER autenticado
- **GET (propio):** Solo WORKER autenticado
- **GET (público):** Cualquiera (sin autenticación)
- **PATCH/DELETE:** Solo dueño WORKER

**Badge Verificado UI:**

Mostrar badge "✓ Verificado" cuando `is_external_work === false`:

```javascript
function PortfolioCard({ item }) {
  return (
    <div className="portfolio-card">
      <img src={item.image_url} alt={item.title} />
      <h3>
        {item.title}
        {!item.is_external_work && (
          <span className="verified-badge">✓ Verificado</span>
        )}
      </h3>
      {item.order_info && (
        <p className="client-info">
          Cliente: {item.order_info.client_name}
        </p>
      )}
    </div>
  );
}
```

**Ejemplo de Galería UI:**

```javascript
// Cargar portfolio al ver perfil de trabajador
async function loadWorkerPortfolio(workerId) {
  const response = await fetch(
    `http://localhost:8000/api/users/workers/${workerId}/portfolio/`
  );
  const portfolio = await response.json();
  
  const gallery = document.getElementById('portfolio-gallery');
  portfolio.forEach(item => {
    const card = `
      <div class="portfolio-card">
        <img src="${item.image_url}" alt="${item.title}" />
        <h3>${item.title}</h3>
        <p>${item.description}</p>
        <small>${new Date(item.created_at).toLocaleDateString()}</small>
      </div>
    `;
    gallery.innerHTML += card;
  });
}
```

---

## 5. Sistema de Recomendación IA

Sistema de búsqueda semántica basado en Machine Learning (TF-IDF) que analiza biografías de trabajadores.

### 5.1 Búsqueda Semántica

```http
POST /api/users/workers/recommend/
```

**Público** (opcional: autenticado para tracking)

**Request Body:**

```json
{
  "query": "necesito un plomero urgente para reparar fuga de agua",
  "language": "es",
  "strategy": "hybrid",
  "top_n": 5,
  
  "latitude": -12.046373,
  "longitude": -77.042754,
  "max_distance_km": 20,
  "min_rating": 4.0,
  "profession": "PLUMBER"
}
```

**Parámetros:**

| Campo               | Tipo   | Requerido | Default | Descripción                               |
| ------------------- | ------ | --------- | ------- | ------------------------------------------ |
| `query`           | string | ✅        | -       | Consulta en lenguaje natural (min 3 chars) |
| `language`        | string | ❌        | "es"    | "es" o "en" (solo "es" funcional)          |
| `strategy`        | string | ❌        | "tfidf" | "tfidf", "fallback", "hybrid"              |
| `top_n`           | int    | ❌        | 5       | Cantidad de resultados (1-20)              |
| `latitude`        | float  | ❌        | null    | Latitud del usuario                        |
| `longitude`       | float  | ❌        | null    | Longitud del usuario                       |
| `max_distance_km` | float  | ❌        | 50      | Radio de búsqueda en km                   |
| `min_rating`      | float  | ❌        | null    | Rating mínimo (0-5)                       |
| `profession`      | string | ❌        | null    | Filtrar por profesión                     |

**Response (200 OK):**

```json
{
  "query": "necesito un plomero urgente para reparar fuga de agua",
  "spelling_corrections": {},
  "processed_query": "necesito plomero urgente reparar fuga agua",
  "strategy_used": "hybrid",
  "total_results": 3,
  
  "recommendations": [
    {
      "id": 1,
      "user": {
        "id": 45,
        "first_name": "Juan",
        "last_name": "Pérez",
        "role": "WORKER",
        "avatar": null
      },
      "profession": "PLUMBER",
      "bio": "Plomero con 8 años de experiencia en reparaciones urgentes...",
      "years_experience": 8,
      "hourly_rate": "350.00",
      "is_verified": true,
      "average_rating": 4.7,
      "latitude": -12.0789,
      "longitude": -77.0234,
  
      // Campos de recomendación (planos para frontend)
      "recommendation_score": 0.8534,
      "matched_keywords": ["plomero", "reparaciones", "urgente", "fuga"],
      "explanation": "85% relevante - coincide con: plomero, reparaciones, urgente - a 4.7km",
  
      // Detalles completos (opcional, para análisis avanzado)
      "recommendation_details": {
        "semantic_similarity": 0.8534,
        "relevance_percentage": 85.34,
        "distance_km": 4.72,
        "distance_factor": 0.9156,
        "normalized_score": 0.7821,
        "matched_terms_count": 4
      }
    }
  ],
  
  "performance_ms": 52.3,
  "cache_hit": true,
  "log_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

`explanation` viene redactada para mostrarla tal cual. Con `hybrid`, quien sale por su oficio y no comparte ninguna palabra con la consulta trae `matched_keywords` vacío y dice «coincide por su oficio» en lugar de «coincide con: ...», por ejemplo `"49% relevante - coincide por su oficio - a 1.2km"`.

`spelling_corrections` dice qué palabras de la consulta se corrigieron antes de buscar, por ejemplo `{"electrisista": "electricista"}`, y va vacío si no se corrigió ninguna.

Sugerencia para la interfaz: si no va vacío, mostrar «Resultados para *electricista*». Una palabra bien escrita que no sale en ninguna biografía también puede cambiarse («soldar» → «solar»), y así quien busca lo ve.

`log_id` identifica la búsqueda. El frontend lo manda al registrar el clic en un resultado (5.4) y al crear la orden con ese trabajador (6.1); con eso el endpoint de analytics (5.3) calcula el CTR, el MRR y la conversión del uso real.

**Errores Comunes:**

**400 Bad Request - Query muy corto:**

```json
{
  "query": ["La búsqueda debe tener al menos 3 caracteres"]
}
```

**400 Bad Request - Idioma no soportado:**

```json
{
  "language": ["Inglés no soportado actualmente. Use \"es\" para español. Funcionalidad en desarrollo."]
}
```

**503 Service Unavailable - Modelo no entrenado:**

```json
{
  "error": "Recommendation engine error",
  "detail": "Modelo no entrenado",
  "hint": "El modelo ML puede no estar entrenado. Ejecuta: python manage.py train_recommendation_model"
}
```

---

### 5.2 Health Check del Sistema IA

```http
GET /api/users/workers/recommendation-health/
```

**Requiere autenticación:** ✅ (Cualquier rol)

**Response (200 OK):**

```json
{
  "status": "ready",
  "model_trained": true,
  "corpus_size": 156,
  "vocabulary_size": 487,
  "model_last_trained": "2026-01-28T08:30:15Z",
  "cache_status": "connected",
  "avg_response_time_ms": 52.3,
  "recent_errors_count": 0,
  "recommendations": [],
  "checked_at": "2026-01-28T14:22:10Z"
}
```

**Estados Posibles:**

- `"ready"` - Sistema listo para uso (200)
- `"not_trained"` - No hay modelo ni trabajadores con quienes entrenarlo (503). Si solo falta el modelo, esta llamada lo entrena y responde `"ready"`
- `"degraded"` - Funcional con warnings (200)
- `"unhealthy"` - Sistema con errores críticos (503)

---

### 5.3 Analytics (Solo Admins)

```http
GET /api/users/workers/recommendation-analytics/?days=30
```

**Headers:** `Authorization: Bearer {token}` (IsAdminUser)

**Query Parameters:**

- `days` (int): Rango de días para análisis (default: 30)

**Response (200 OK):**

```json
{
  "total_queries": 1523,
  "unique_users": 87,
  "avg_response_time_ms": 52.3,
  "cache_hit_rate": 0.78,
  "avg_results_per_query": 8.4,
  "avg_ctr": 0.42,
  "avg_conversion_rate": 0.18,
  "avg_mrr": 0.76,
  "top_query_terms": [
    {"term": "plomero", "count": 245},
    {"term": "electricista", "count": 189}
  ],
  "ab_test_results": {...},
  "corpus_health": {...},
  "date_range": {
    "from": "2025-12-29",
    "to": "2026-01-28"
  }
}
```

---

### 5.4 Registrar un Clic en un Resultado

```http
POST /api/users/workers/recommend/{log_id}/click/
```

**Headers:** `Authorization: Bearer {token}` si la búsqueda se hizo con sesión. Una búsqueda anónima acepta clics sin sesión: basta con su `log_id`.

**Request Body:**

```json
{
  "worker_id": 5
}
```

`worker_id` es el `id` del trabajador en `recommendations`. La posición no se manda: el backend la saca de los resultados guardados con la búsqueda.

**Response (200 OK):** el clic con el que se queda la búsqueda.

```json
{
  "log_id": "550e8400-e29b-41d4-a716-446655440000",
  "worker_clicked": 5,
  "click_position": 0
}
```

Cada búsqueda guarda un solo clic, el mejor situado (`click_position` empieza en 0), porque el MRR cuenta el primer resultado útil de la lista. Un clic más abajo que el guardado no cambia nada y la respuesta devuelve el que ya estaba.

Sugerencia para la interfaz: mandarlo al abrir el perfil desde un resultado, sin esperar la respuesta y sin mostrar sus errores. Un clic que no llega solo resta una medición.

**Errores:**

- `400 Bad Request`: falta `worker_id`, o el trabajador no estaba en los resultados de esa búsqueda o ya no existe.
- `404 Not Found`: la búsqueda no existe o la hizo otro usuario.

### 5.5 Cuéntame qué pasa (IA-02)

```http
POST /api/intake/
```

El cliente describe el problema con sus palabras y recibe una solicitud: oficio, urgencia, resumen, palabras para buscar y, si falta un dato, hasta dos preguntas. Detalle en `docs/PROBLEM_INTAKE.md`.

**Headers:** `Authorization: Bearer {token}` (cualquier rol).

**Request Body:**

```json
{
  "text": "Se me tapó el lavaplatos y el agua no baja"
}
```

`text`: de 10 a 1000 caracteres.

**Response (200 OK):**

```json
{
  "intake_id": "7d0c5e7a-2f4b-4d61-9a43-0f3a8f0b9c11",
  "source": "model",
  "fallback_reason": "",
  "request": {
    "in_scope": true,
    "profession": "PLUMBER",
    "urgency": "SOON",
    "summary": "El lavaplatos de la cocina está tapado y el agua no baja.",
    "search_query": "plomero destapar lavaplatos",
    "questions": ["¿Desde cuándo está tapado?"]
  }
}
```

- `source`: `model` (contestó el modelo), `cache` (la misma descripción, contestada antes por el modelo) o `rules` (palabras clave, sin modelo).
- `fallback_reason`: por qué contestaron las reglas; vacío si contestó el modelo. Valores: `disabled`, `no_key`, `not_recorded`, `daily_limit`, `cooling_down`, `rate_limited`, `timeout`, `http_error`, `unreachable`, `bad_response`, `invalid_output`.
- `request.profession`: `PLUMBER`, `ELECTRICIAN`, `MASON`, `PAINTER`, `CARPENTER` u `OTHER`.
- `request.urgency`: `URGENT` (daño o peligro en curso, o lo necesita hoy), `SOON` (próximos días) o `FLEXIBLE` (sin prisa, mejoras o cotizaciones).
- `request.in_scope`: `false` si el texto no es un trabajo para la casa (un saludo, una pregunta general). Entonces el oficio es `OTHER`, la urgencia `FLEXIBLE` y los textos van vacíos.
- Los teléfonos, correos, enlaces, direcciones con número y cédulas salen como `[teléfono]`, `[correo]`, `[enlace]`, `[dirección]` y `[número]`.

Para buscar trabajadores: `POST /api/users/workers/recommend/` (sección 5.1) con `query` = `request.search_query` y, si `request.profession` no es `OTHER`, el filtro `profession`.

Sugerencias para la interfaz: con `source: "rules"` la solicitud es más pobre (el resumen repite el texto y no hay preguntas), así que conviene mostrar solo el oficio y la urgencia; con `in_scope: false`, pedir que describa el problema de la casa en vez de buscar.

**Errores:**

- `400 Bad Request`: falta `text` o no tiene entre 10 y 1000 caracteres.
- `401 Unauthorized`: sin sesión.
- `429 Too Many Requests`: más de 10 interpretaciones por minuto.

```http
GET /api/intake/
```

Los ejemplos para ofrecer en el formulario, con su respuesta medida:

```json
{
  "examples": ["Se me tapó el lavaplatos y el agua no baja", "..."],
  "min_chars": 10,
  "max_chars": 1000
}
```

### 5.6 Panel de calidad de la IA (Solo Admins, IA-11)

```http
GET /api/admin/ai-quality/?date_from=2026-11-16&date_to=2026-12-15&prompt_version=v2
```

**Headers:** `Authorization: Bearer {token}` (IsAdminUser)

**Query Parameters (todos opcionales):**

- `date_from`, `date_to` (`AAAA-MM-DD`): fechas de Colombia, los dos días incluidos. Por defecto, los últimos 30 días hasta hoy; como mucho, 366.
- `prompt_version`: solo las llamadas de esa versión del prompt en `intake`. No filtra `search` ni `prompt_versions`.

**Response (200 OK)**, resumida (qué significa cada cifra: «Panel de calidad» en `docs/PROBLEM_INTAKE.md`):

```json
{
  "range": {"from": "2026-11-16", "to": "2026-12-15", "days": 30, "timezone": "America/Bogota"},
  "prompt_version": null,
  "current_prompt_version": "v2",
  "intake": {
    "calls": 11,
    "by_source": {"model": {"count": 4, "share": 0.3636}, "cache": {...}, "rules": {...}, "guard": {...}},
    "fallback_reasons": [{"reason": "timeout", "count": 2, "share": 0.1818}],
    "latency_ms": {"all": {"calls": 11, "mean": 2765.0, "p95": 12000.0}, "model": {...}, "cache": {...}, "rules": {...}, "guard": null},
    "privacy": {"redactions": 4, "calls_with_redactions": 3, "calls_with_redactions_share": 0.2727,
                "blocked_sentences": 3, "calls_with_blocked_sentences": 2, "calls_with_blocked_sentences_share": 0.1818},
    "usage": {"model_calls": 6, "turned_away": 1, "prompt_tokens": 4450, "completion_tokens": 1474, "total_tokens": 5924,
              "per_answer": {"answers": 3, "prompt": 1100.0, "completion": 150.0, "total": 1250.0}},
    "daily": {
      "limits": {"model_calls": 90, "tokens": 200000},
      "peak_model_calls": {"date": "2026-12-10", "value": 4},
      "peak_tokens": {"date": "2026-12-10", "value": 3304},
      "days_over_call_limit": 0, "days_over_token_quota": 0, "days_with_turned_away": 1,
      "days": [{"date": "2026-12-10", "model_calls": 4, "turned_away": 1, "prompt_tokens": 2150, "completion_tokens": 1154, "total_tokens": 3304}]
    }
  },
  "prompt_versions": [
    {"version": "v2", "calls": 9, "first_at": "2026-12-09T09:00:00-05:00", "last_at": "2026-12-10T16:00:00-05:00",
     "by_source": {...}, "model_latency_ms": {"calls": 3, "mean": 1300.0, "p95": 1800.0},
     "tokens_per_answer": {"answers": 3, "prompt": 1100.0, "completion": 150.0, "total": 1250.0}}
  ],
  "search": {
    "total_queries": 4, "unique_users": 1, "avg_response_time_ms": 52.5, "cache_hit_rate": 0.25,
    "avg_results_per_query": 3.0, "avg_ctr": 0.5, "avg_conversion_rate": 0.25, "avg_mrr": 0.75,
    "by_strategy": {"tfidf": {"queries": 2, "avg_ctr": 1.0, "avg_conversion_rate": 0.5, "avg_response_time_ms": 50.0}}
  }
}
```

Sin llamadas, `share`, la latencia y `per_answer` salen en `null`; sin búsquedas, las tasas de `search` también. `daily.days` trae todos los días del rango, también los vacíos.

**Errores:**

- `400 Bad Request`: una fecha mal escrita, `date_from` después de `date_to` o más de 366 días.
- `401 Unauthorized`: sin sesión. `403 Forbidden`: la cuenta no es de administrador.
- `429 Too Many Requests`: más de 30 peticiones por minuto.

### 5.7 El agente que propone a quién contratar (IA-04)

Una conversación: la persona cuenta qué necesita, el agente pregunta o busca y propone hasta tres trabajadores con el borrador de la solicitud. Nunca crea una orden. Detalle en `docs/AGENT_API.md`.

**Headers:** `Authorization: Bearer {token}` (cualquier rol).

```http
GET /api/agent/
```

Dice si el agente está encendido, para saber si ofrecerlo. **Response (200 OK):**

```json
{
  "available": true
}
```

Con `false`, el servidor no tiene `HIRING_AGENT_ENABLED`, que es como nace: las otras cuatro peticiones contestan entonces `404`, también sin sesión.

```http
POST /api/agent/conversations/
```

Empieza una conversación. Sin cuerpo. **Response (201 Created):**

```json
{
  "id": "0b6f3c0e-5a55-4c0e-9d0a-6f0f4c1f7a55",
  "created_at": "2026-12-23T16:45:25.811000-05:00",
  "updated_at": "2026-12-23T16:45:25.811000-05:00",
  "busy": false,
  "messages": []
}
```

No hay un endpoint que liste las conversaciones: guarda el `id` para volver a ella. Se borra sola tras 30 días sin mensajes, o con la cuenta.

```http
POST /api/agent/conversations/{id}/messages/
```

```json
{
  "text": "Se me tapó el sanitario del baño y quiero un plomero puntual"
}
```

`text`: de 1 a 1000 caracteres. **Puede tardar hasta un minuto.** **Response (200 OK):**

```json
{
  "kind": "proposal",
  "text": "",
  "proposal": {
    "description": "Destapar el sanitario del baño",
    "options": [
      {
        "worker": {
          "id": 5,
          "name": "Carlos R.",
          "profession": "PLUMBER",
          "average_rating": 4.8,
          "hourly_rate": 45000.0,
          "years_experience": 12,
          "distance_km": null,
          "is_demo": false
        },
        "reason": "Es el mejor calificado, con 4,8",
        "reason_kept": true,
        "available": true,
        "meets": true,
        "review": "Llegó a la hora exacta y resolvió la fuga rápido."
      }
    ],
    "quality": "punctuality",
    "notice": ""
  },
  "source": "model",
  "fallback_reason": ""
}
```

- `kind`: `message` (el agente pregunta o contesta: está en `text`, con saltos de línea, y `proposal` es `null`) o `proposal` (de una a tres opciones, de la mejor a la peor, y `text` vacío).
- `worker.id` es el del perfil de trabajador, el mismo de la búsqueda (5.1) y de las órdenes. `average_rating`, `hourly_rate`, `years_experience` y `distance_km` pueden venir en `null`: sin reseñas, sin tarifa, sin años declarados o sin una zona en la conversación.
- `worker.is_demo`: ese perfil es inventado y sirve de ejemplo, como en `user`. El modelo no lo sabe ni elige por eso, así que hay que decirlo al lado de la opción: desde ahí se contrata sin pasar por la ficha.
- `reason`: por qué encaja, en una frase. Sus cifras están comprobadas con los datos del trabajador.
- `reason_kept`: `true` si esa frase la escribió el modelo. Con `false` solo repite los datos de `worker`: pasa siempre con las reglas, y cuando una cifra del modelo no era la del trabajador.
- `quality`: lo que la persona pidió y solo cuentan las reseñas: `punctuality`, `cleanliness`, `manners` u `honesty`. Vacío si no pidió nada de eso. Vale para el resto de la conversación, hasta que pida otra cosa de la lista.
- `meets`: si ese trabajador la cumple, según sus reseñas. `null` es que no lo dicen, o que no hay `quality`. Primero salen los `true`, después los `null` y al final los `false`.
- `review`: la reseña en la que se basa ese `true` o ese `false`, hasta 300 caracteres; vacía con `null`. La lee un modelo (o unas listas de palabras, con las reglas) y se puede equivocar, así que conviene enseñarla. Puede traer datos tapados (`[teléfono]`).
- `notice`: una frase para la persona, en español, cuando nadie cumple `quality` o nadie llega a las estrellas que pidió. Vacía si no hay nada que avisar.
- `source`: `model`, `rules` (contestaron las reglas, sin modelo) o `guard` (no se le preguntó a nadie, y ni el mensaje ni la respuesta se guardan en la conversación). Hay dos casos de `guard`: el mensaje solo traía órdenes para el asistente, o la conversación ya tiene 50 mensajes de la persona y `text` pide empezar otra.
- `fallback_reason`: por qué contestaron las reglas; vacío en los otros casos. A los valores de 5.5 se añaden `person_limit` (la cuenta gastó sus mensajes con el modelo de las últimas 24 horas), `step_limit` (el modelo no terminó) y `too_long` (la petición no cabe en el modelo).

**Para contratar**, la persona elige una opción, revisa el borrador y se usa el endpoint de siempre: `POST /api/orders/` (6.1) con `worker` = `worker.id` y `description` = `proposal.description`, sin `recommendation_log_id`.

```http
GET /api/agent/conversations/{id}/
```

La conversación como la vio la persona, en orden. El cuerpo es el del 201, con los mensajes:

```json
{
  "messages": [
    {"role": "client", "kind": "message", "text": "Se me tapó el sanitario del baño y quiero un plomero puntual", "proposal": null},
    {"role": "agent", "kind": "proposal", "text": "", "proposal": {"description": "...", "options": ["..."], "quality": "punctuality", "notice": ""}}
  ]
}
```

- Los mensajes de la persona vuelven como se guardaron: con los teléfonos, correos, enlaces, direcciones y documentos que se reconocen tapados (`[teléfono]`), y sin las frases que daban órdenes al asistente. Un nombre o una dirección escrita de otra forma se quedan (`docs/AGENT_API.md`, «Lo que se guarda»).
- Las opciones de una propuesta vieja salen con los datos de hoy, y `reason_kept` pasa a `false` si la razón tenía una cifra que cambió. Con `available: false`, esa persona ya no puede recibir solicitudes. Si su cuenta se borró no sale, así que `options` puede quedar vacía. El orden, `quality`, `meets`, `review` y `notice` son los de aquel día.
- `busy: true`: se está contestando un mensaje, que aún no está en `messages`.

```http
DELETE /api/agent/conversations/{id}/
```

`204 No Content`. No queda ningún mensaje, tampoco si se estaba contestando uno. Lo que no tiene texto (quién contestó, cuánto tardó, los pasos) se queda un tiempo: `docs/AGENT_API.md`, «Lo que se guarda».

**Errores:**

- `400 Bad Request`: falta `text`, está vacío o pasa de 1000 caracteres.
- `401 Unauthorized`: sin sesión.
- `404 Not Found`: la conversación no existe o es de otra persona (la respuesta es la misma), o el agente está apagado.
- `409 Conflict`: `{"detail": "...", "code": "busy"}`. Se está contestando otro mensaje de esa conversación, por ejemplo en otra pestaña. `detail` se le puede enseñar a la persona.
- `429 Too Many Requests`: más de 10 peticiones `POST` del agente por minuto.

Sugerencias para la interfaz: mientras llega la respuesta, bloquear el envío y decir que puede tardar. A quien escribe deprisa le puede tardar unos 30 segundos, porque el agente espera a que vuelva a haber cuota del modelo. Si la petición se corta (tiempo agotado, sin red), no repetir el mensaje: leer la conversación hasta que `busy` sea `false`, porque la respuesta se guarda igual. Con `source: "rules"`, decir que es una búsqueda simple. Con `notice`, enseñarlo antes que las opciones.

### 5.8 Evaluaciones de la IA (Solo Admins)

Lo que se midió de cada función de IA, al lado de su línea base: las reglas o la búsqueda por palabras. Sale de los ficheros con resultados que guarda el repositorio, así que tiene contenido también un día sin tráfico. Trae cifras y claves, sin textos: los pone la web en cada idioma.

```http
GET /api/admin/metrics/ai-evaluations/
```

**Headers:** `Authorization: Bearer {token}` (IsAdminUser)

**Response (200 OK)**, con una sola de las evaluaciones, la del asistente para contratar:

```json
{
  "evaluations": [
    {
      "key": "hiring_agent",
      "metric": {"key": "scenarios_completed", "min": 0, "max": 1, "higher_is_better": true},
      "cases": 16,
      "unit": "scenarios",
      "held_out": false,
      "graded_by": "code",
      "measured_on": "2026-12-22",
      "repeated_in_ci": false,
      "results": [
        {"name": "rules", "value": 0.8125, "count": 13, "of": 16, "baseline": true, "in_use": false,
         "model": null, "prompt_version": null, "evidence": "computed", "measured_on": "2026-12-22"},
        {"name": "gpt-oss-20b", "value": 1.0, "count": 16, "of": 16, "baseline": false, "in_use": true,
         "model": "openai/gpt-oss-20b", "prompt_version": "a6", "evidence": "live", "measured_on": "2026-12-22"}
      ],
      "comparisons": [
        {"name": "gpt-oss-20b", "against": "rules", "interval_95": null, "p_value": 0.25, "significant": false}
      ],
      "also_measured": [{...}, {...}],
      "written_by": "language_model",
      "human_reviewed": false,
      "source": "hiring_agent/eval/live_runs.json",
      "docs": "docs/HIRING_AGENT.md"
    }
  ]
}
```

- `evaluations`: una por función, en el orden de la tabla de abajo. Si el fichero de una falta o está roto, esa no sale y las demás sí: no des por hecho que están todas.
- `metric`: `min` y `max` son los extremos de la escala. `max` es `null` cuando la cifra es una cuenta sin tope, como los tokens. Con `higher_is_better: false`, menos es mejor.
- `cases` y `unit`: cuántos casos se midieron, y de qué son.
- `held_out`: con `true`, los casos no se usaron para ajustar nada. Con `false` son los mismos con los que se ajustó, y la cifra puede salir mejor de lo que saldría con otros: hay que decirlo. `null` si no aplica (un día simulado).
- `graded_by`: quién dijo qué respuestas están bien. `code`: se comparan con lo que se esperaba. `language_model`: las leyó un modelo de lenguaje.
- `measured_on`: el día de la medición; en la medida entera, el más nuevo de sus resultados. `null` si el fichero no lo dice.
- `repeated_in_ci`: si las pruebas la repiten en cada cambio. Es `false` cuando un resultado es `live`.
- `results`: la línea base (`baseline`) va primero, si la hay. `value` está en la escala de `metric`; `count` y `of` son los dos números de los que sale, o `null` si no es una parte de algo.
- `in_use`: lo que contesta primero en este servidor, con la configuración que tiene ahora. Puede no haber ninguno: la función está apagada, usa un modelo o unas instrucciones que no se midieron, o lo que usa no entra en esa medida (la búsqueda sola no redacta respuestas, así que no sale en `answers_right`). Hay varios si la pasarela reparte las peticiones entre modelos.
- `model` y `prompt_version`: qué modelo contestó y con qué versión de las instrucciones; `null` si no hay modelo o el fichero no lo dice.
- `evidence`: de dónde sale la cifra. `computed`: la calcula el código. `recorded`: un modelo contestó una vez, sus respuestas están guardadas y las pruebas las corrigen otra vez. `live`: contestó una vez y solo se apuntó el resultado, que nadie puede repetir igual. `simulated`: la calcula el código con un tráfico inventado.
- `comparisons`: si la diferencia entre `name` y `against` es más que azar. Lo dice `p_value` (prueba de McNemar, por debajo de 0,05), `interval_95` (el intervalo del 95 % de la diferencia, si no contiene el 0) o, cuando los dos son `null`, el documento. Con `significant: false` no se puede decir que uno sea mejor. De una pareja que no sale, no se ha mirado.
- `also_measured`: otras medidas de la misma función, cada una con los campos que van de `metric` a `comparisons`.
- `written_by`: quién escribió los casos. `language_model`: un modelo de lenguaje. `rule_author`: la misma persona que diseñó la regla con la que se mide. `null`: el repositorio no lo dice. `human_reviewed` es `false` cuando ninguna persona los ha revisado, y `null` si no consta.
- `source` y `docs`: rutas del repositorio al fichero de las cifras y al documento que las explica.

Todas las claves, con la métrica principal primero:

| `key` | `metric.key` y `unit` | `name` de los resultados |
| --- | --- | --- |
| `worker_search` | `ndcg_at_5`: el orden de los 5 primeros trabajadores (`queries`) | `tfidf`, por palabras. `hybrid`, también con el oficio y la calificación (la cercanía no entra en la medición). `vectors`, por el significado. `tfidf_vectors` y `hybrid_vectors`, dos listas juntas. `hybrid_trade_vectors`, el híbrido, con el significado contando en la nota |
| `problem_intake` | `trade_accuracy`, `urgency_accuracy` y `scope_accuracy`: acierta el oficio, la urgencia y si es un trabajo para la casa (`descriptions`) | `rules`, `gpt-oss-20b` y `gpt-oss-120b`, el de respaldo |
| `hiring_agent` | `scenarios_completed`: conversaciones que terminan como debían (`scenarios`). `verdicts_right`: dice bien si un trabajador cumple lo que se pidió (`verdicts`). La primera sale dos veces: con los escenarios con los que se ajustó y con los que no | `rules` y `gpt-oss-20b` |
| `help_retrieval` | `recall_at_5`: qué parte de los pasajes que sirven sale entre los 5 primeros. `ndcg_at_5`: en qué orden. `answered`: contesta cuando hay respuesta. `silent_without_answer`: calla cuando no la hay (`questions`) | `words`, `vectors` y `hybrid`, las dos juntas |
| `help_answers` | `answers_right`: contesta lo que se preguntó. `answers_fully_supported`: todas sus frases están en los pasajes que cita. `answered` y `silent_without_answer`, como arriba (`questions`) | `search`, los pasajes sin respuesta redactada. `search_then_model`, el modelo solo si la búsqueda dice que hay respuesta. `model`, el modelo siempre |
| `help_review` | `wrong_sentences_found`: de las frases con algo que no está en lo que citan, las que encuentra. `good_sentences_accused`: de las que sí están, las que da por malas (`sentences`). `answers_shown_with_an_error`: de las respuestas que llegan a la persona, las que llevan alguna de esas frases. `good_answers_shown`: de las que están bien, las que le llegan (`answers`) | `common_words`, contar cuántas palabras de la frase están en lo que cita. `no_review`, sin revisar. `model`, el segundo modelo |
| `chat_agreements` | `agreements_right` y `agreements_made_up`: acuerdos que encuentra y que se inventa. `chats_without_errors`: chats leídos sin un solo fallo (`chats`) | `rules`. `model`, como lo usa la app. `model_without_rules` y `model_without_checks`, el mismo sin la ayuda de las reglas o sin las comprobaciones |
| `trade_classifier` | `macro_f1`: el F1 medio de los seis oficios, sin pesos (`texts`) | `rules` y `classifier`, un modelo pequeño entrenado aquí |
| `review_aspects` | `macro_f1`: el F1 medio de los cuatro aspectos (`reviews`). `complaints_read_as_praise`: quejas leídas como elogios (`complaints`) | `rules`, `trained_model` y `both` |
| `model_gateway` | `answered_by_a_model`: peticiones de un día simulado que contesta un modelo y no las reglas (`requests`) | `no_fallback` y las estrategias `priority`, `round_robin`, `most_quota_left` y `lowest_latency` |
| `agent_memory` | `prompt_tokens`: lo que pesa la siguiente llamada. `facts_kept`: datos que siguen en ella (`turns`). `last_answers_right`: últimos mensajes bien contestados (`conversations`) | `whole_log`, el registro entero. `without_results`, sin lo que devolvieron las herramientas. `app`, lo que manda la aplicación. `notes`, con notas de los turnos viejos. `last_two_turns`, solo los dos últimos |

**Errores:** `401 Unauthorized` sin sesión y `403 Forbidden` si la cuenta no es de administrador. Lee de memoria, así que no tiene un límite propio: le toca el general de la [sección 12](#12-rate-limiting).

---

## 6. Órdenes de Servicio

### 6.1 Crear Orden

```http
POST /api/orders/
```

**Headers:** `Authorization: Bearer {token}` (cualquier rol)

**Request Body:**

```json
{
  "worker": 5,
  "description": "Reparación de fuga en baño principal",
  "recommendation_log_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

`recommendation_log_id` es opcional: el `log_id` de la búsqueda desde la que el cliente llegó al trabajador (5.1). La orden cuenta como contratación de esa búsqueda en el endpoint de analytics, y también como clic si el clic no llegó. Solo cuenta la primera orden de cada búsqueda. Si falta, está mal formado, es de otro cliente o el trabajador no estaba en los resultados, la orden se crea igual y no se registra nada. No vuelve en la respuesta.

**Response (201 Created):**

```json
{
  "id": 42,
  "client": 1,
  "client_email": "cliente@example.com",
  "client_name": "Ana González",
  "worker": 5,
  "worker_name": "María González",
  "worker_hourly_rate": "350.00",
  "description": "Reparación de fuga en baño principal",
  "status": "PENDING",
  "status_display": "Pending",
  "agreed_price": null,
  "pending_hours": 0.0,
  "has_review": false,
  "created_at": "2026-01-28T10:30:00Z",
  "updated_at": "2026-01-28T10:30:00Z"
}
```

`client_name` es el nombre y el apellido, o el correo si la cuenta no tiene nombre, igual que `worker_name`. `pending_hours` suma las horas que el cliente todavía no aprueba y `has_review` dice si la orden ya tiene reseña. Los tres son de solo lectura y van en todas las respuestas que traen una orden: al crearla, en la lista, en el detalle y al cambiar su estado.

**Status Values:**

- `PENDING` - Pendiente (creada)
- `ACCEPTED` - Aceptada por trabajador
- `IN_ESCROW` - En depósito de garantía
- `COMPLETED` - Completada
- `CANCELLED` - Cancelada

---

### 6.2 Listar Órdenes

```http
GET /api/orders/list/
```

**Headers:** `Authorization: Bearer {token}`

**Query Parameters:**

- `status` (string): Filtrar por estado
- `role` (string): "client" | "worker" (auto-detectado por el token)
- `page` (int)
- `page_size` (int)

**Response:** Paginado similar a trabajadores

---

### 6.3 Detalle de Orden

```http
GET /api/orders/{id}/
```

**Headers:** `Authorization: Bearer {token}`

**Response:** Objeto completo de orden

---

### 6.4 Actualizar Estado

```http
PATCH /api/orders/{id}/status/
```

**Headers:** `Authorization: Bearer {token}`

**Request Body:**

```json
{
  "status": "ACCEPTED"
}
```

**Transiciones válidas (máquina de estados):**

| Desde | Hacia | Actor permitido |
|-------|-------|-----------------|
| `PENDING` | `ACCEPTED` | Trabajador |
| `ACCEPTED` | `IN_ESCROW` | Cliente (simula pago en garantía) |
| `IN_ESCROW` | `COMPLETED` | Cliente (libera el pago) |
| `PENDING` o `ACCEPTED` | `CANCELLED` | Cliente o Trabajador |

Cualquier otra transición devuelve `403 Forbidden`. No existe el estado
`IN_PROGRESS`; los estados válidos son `PENDING`, `ACCEPTED`, `IN_ESCROW`,
`COMPLETED`, `CANCELLED`.

---

### 6.5 Resumen de Precio

```http
GET /api/orders/{id}/price-summary/
```

**Headers:** `Authorization: Bearer {token}` (el cliente o el trabajador de la orden)

**Response (200 OK):**

```json
{
  "order_id": 42,
  "worker_hourly_rate": 40000.0,
  "total_hours_approved": 3.5,
  "total_hours_pending": 2.0,
  "payment_approved": 140000.0,
  "payment_pending": 80000.0,
  "agreed_price": 140000.0,
  "can_complete_order": true
}
```

En pesos colombianos. El precio de la orden (`agreed_price`) son las horas aprobadas por la tarifa que tenía el trabajador al aceptarla. `can_complete_order` es `true` cuando ese precio es mayor que cero; si no, llega `null` o `0.0`, nunca `false`.

---

## 7. Registro de Horas

### 7.1 Listar Horas de una Orden

```http
GET /api/orders/{order_id}/work-hours/
```

**Headers:** `Authorization: Bearer {token}` (el cliente o el trabajador de la orden)

**Response (200 OK):**

```json
{
  "count": 1,
  "next": null,
  "previous": null,
  "results": [
    {
      "id": 1,
      "service_order": 42,
      "date": "2026-01-28",
      "hours": "3.50",
      "description": "Reparación de tubería principal",
      "approved_by_client": false,
      "calculated_payment": "140000.00",
      "status_display": "Pending Approval",
      "worker_name": "María González",
      "created_at": "2026-01-28T10:30:00-05:00",
      "updated_at": "2026-01-28T10:30:00-05:00"
    }
  ]
}
```

Van de diez en diez (`?page=`), de la fecha más reciente a la más antigua. `status_display` es un texto para enseñar, y hoy llega siempre en inglés: si está aprobado lo dice `approved_by_client`.

---

### 7.2 Registrar Horas

```http
POST /api/orders/{order_id}/work-hours/
```

**Headers:** `Authorization: Bearer {token}` (role=WORKER)

**Request Body:**

```json
{
  "service_order": 42,
  "date": "2026-01-28",
  "hours": 3.5,
  "description": "Reparación de tubería principal"
}
```

`service_order` es la misma orden de la ruta y es obligatorio; `description`, no. Un registro por día, de 24 horas como mucho, sin fechas futuras y con la orden en `ACCEPTED` o `IN_ESCROW`: si no, 400.

**Response (201 Created):** el registro, como en 7.1.

---

### 7.3 Aprobar Horas

```http
POST /api/orders/{order_id}/work-hours/{id}/approve/
```

**Headers:** `Authorization: Bearer {token}` (role=CLIENT, dueño de la orden)

**Request Body:**

```json
{
  "approved": true
}
```

Con `false` retira la aprobación. En los dos casos se vuelve a calcular el precio de la orden, y hace falta que siga en `ACCEPTED` o `IN_ESCROW`: si no, 400.

**Response (200 OK):**

```json
{
  "id": 1,
  "approved_by_client": true,
  "calculated_payment": 140000.0,
  "order_agreed_price": 140000.0,
  "message": "Hours approved successfully"
}
```

---

### 7.4 Corregir o borrar horas

```http
PATCH /api/orders/{order_id}/work-hours/{id}/
DELETE /api/orders/{order_id}/work-hours/{id}/
```

**Headers:** `Authorization: Bearer {token}` (el trabajador de la orden)

`PATCH` acepta `hours` y `description`. Solo con la orden en `ACCEPTED` o `IN_ESCROW` y antes de que el cliente apruebe el registro: si no, 400.

---

## 8. Mensajería

### 8.1 Listar Mensajes de Orden

```http
GET /api/orders/{order_id}/messages/?limit=50&before={message_id}
```

**Headers:** `Authorization: Bearer {token}`

Solo para el cliente y el trabajador de la orden (403 para el resto).

**Query params:**

- `limit`: tamaño de página (por defecto 50, máximo 200)
- `before`: solo mensajes anteriores a ese id. Para cargar la página anterior, pasa el
  `next_before` de la respuesta.

**Response (200 OK):** los mensajes más recientes, ordenados del más antiguo al más nuevo.

```json
{
  "order_id": 42,
  "total_messages": 73,
  "limit_applied": 50,
  "has_more": true,
  "next_before": 24,
  "messages": [
    {
      "id": 24,
      "service_order": 42,
      "sender": 1,
      "sender_name": "Juan Pérez",
      "sender_email": "juan@example.com",
      "sender_role": "CLIENT",
      "content": "Hola, ¿cuándo puedes venir?",
      "is_read": true,
      "timestamp": "2026-01-28T10:35:00Z"
    }
  ]
}
```

- `has_more`: hay mensajes más antiguos que esta página.
- `next_before`: id para pedir la página anterior (`null` si no hay más).
- Un `before` que no es un número responde 400.

---

### 8.2 Enviar Mensaje

No hay endpoint REST para enviar: los mensajes se envían por el WebSocket del chat
(ver sección 10), que los guarda y los reenvía a los dos participantes.

---

### 8.3 ¿Qué acordamos? (IA-05)

```http
GET /api/orders/{order_id}/agreements/
POST /api/orders/{order_id}/agreements/
```

**Headers:** `Authorization: Bearer {token}`

Solo para el cliente y el trabajador de la orden, como sus mensajes (403 para el resto, 404 si la
orden no existe). Cómo funciona y qué acierta: [CHAT_AGREEMENTS.md](CHAT_AGREEMENTS.md).

`GET` dice si el chat lo lee un modelo de inteligencia artificial, `{"uses_model": false}`, y no gasta
cuota. Si es `true`, el texto sale del servidor con los datos personales que se reconocen tapados:
la web lo dice antes de pedirlo.

`POST`, sin cuerpo, lee los 200 mensajes más recientes. No cambia ni la orden ni el chat.

**Response (200 OK):**

```json
{
  "anything_agreed": true,
  "message": "",
  "source": "rules",
  "items": [
    {
      "topic": "price",
      "status": "agreed",
      "value": { "amounts": [90000], "per": "job" },
      "proposed_by": "worker",
      "messages": [812, 815]
    },
    {
      "topic": "date",
      "status": "proposed",
      "value": { "date": "2026-11-14" },
      "proposed_by": "client",
      "messages": [818]
    }
  ],
  "pending": ["date", "time", "materials"],
  "unclear": [],
  "messages_read": 8,
  "messages_total": 8,
  "notice": "Lo leyó un programa que busca frases conocidas y puede equivocarse: comprueba cada dato en su mensaje. No cambia la orden, y su precio sale de las horas aprobadas."
}
```

- `items`: cada dato, con los ids de los mensajes de los que sale (los mismos de 8.1). `agreed` tiene
  siempre un mensaje de cada persona; `proposed` es lo que alguien propuso y nadie ha aceptado.
  `proposed_by` es `client` o `worker`.
- `anything_agreed` y `message`: si no hay nada acordado, `message` lo dice con una frase.
- `source`: `model` si lo leyó el modelo, `rules` si lo leyeron las reglas.
- `pending`: los temas sin acuerdo, o con una propuesta posterior sin contestar.
- `unclear`: `[{"topic": "time", "messages": [820]}]`. Algo que se leyó sobre ese tema y que los mensajes no
  prueban: se dice dónde mirar, y no el valor.
- `messages_read` puede ser menor que `messages_total`: en un chat largo se leen los últimos.

| `topic`     | `value`                                                                                                                                                                                    |
| ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `price`     | `amounts`, en pesos: una cifra, o dos si es un rango. `per`: `job` (todo el trabajo), `hour`, `day`, `meter` o `unit`                                                                      |
| `date`      | `date`. Puede haber dos acordadas: un día para mirar y otro para empezar                                                                                                                   |
| `time`      | `kind` y `hours`: `at`, `after` y `before` con una hora (`["08:00"]`), `between` con dos, y `morning`, `afternoon` y `evening` sin ninguna                                                 |
| `materials` | `who`: `included` (los pone el trabajador y van en el precio), `apart` (los pone el trabajador y se pagan aparte) o `client` (los pone el cliente)                                         |

---

## 9. Reseñas

### 9.1 Crear Reseña

```http
POST /api/orders/{order_id}/review/
```

**Headers:** `Authorization: Bearer {token}` (role=CLIENT)

**Request Body:**

```json
{
  "rating": 5,
  "comment": "Excelente trabajo, muy profesional y puntual"
}
```

Para añadir una foto del trabajo, manda los mismos campos como `multipart/form-data` con `image` (opcional).

**Validaciones:**

- Rating: 1-5
- Foto: JPG, PNG o WEBP de hasta 5 MB, igual que las del portafolio (ver 4.7)
- Solo se puede crear una reseña por orden
- La orden debe estar en estado `COMPLETED`

**Response (201 Created):**

```json
{
  "id": 10,
  "order": 42,
  "client": {...},
  "worker": {...},
  "rating": 5,
  "comment": "Excelente trabajo, muy profesional y puntual",
  "created_at": "2026-01-28T18:00:00Z"
}
```

---

### 9.2 Listar Reseñas de Trabajador

```http
GET /api/orders/workers/{worker_id}/reviews/
```

**Requiere autenticación:** ✅ (Cualquier rol)

**Query Parameters:**

- `page` (int)
- `page_size` (int)

**Response (200 OK):**

```json
{
  "count": 23,
  "average_rating": 4.7,
  "results": [
    {
      "id": 10,
      "client": {
        "first_name": "María",
        "last_name": "L."
      },
      "rating": 5,
      "comment": "Excelente trabajo...",
      "created_at": "2026-01-28T18:00:00Z"
    }
  ]
}
```

---

### 9.3 Obtener Reseña de Orden

```http
GET /api/orders/{order_id}/review/
```

**Headers:** `Authorization: Bearer {token}`

**Response (200 OK):** Objeto de reseña o `404` si no existe

---

### 9.4 Reseñas de un trabajador, con `?worker=`

```http
GET /api/reviews/
```

**Requiere autenticación:** ✅ (Cualquier rol)

**Query Parameters:**

- `worker` (int, obligatorio): el trabajador; sin él, 400
- `page`, `page_size`

---

## 10. WebSockets

Para chat en tiempo real entre cliente y trabajador en una orden.

### 10.1 Conectar a Chat de Orden

```
ws://localhost:8000/ws/chat/{order_id}/
```

**Autenticación:** Token JWT en query parameter

```
ws://localhost:8000/ws/chat/42/?token=eyJhbGci...
```

**Ejemplo (JavaScript):**

```javascript
const orderId = 42;
const token = localStorage.getItem('access_token');
const ws = new WebSocket(
  `ws://localhost:8000/ws/chat/${orderId}/?token=${token}`
);

ws.onopen = () => {
  console.log('Conectado al chat');
};

ws.onmessage = (event) => {
  const data = JSON.parse(event.data);
  console.log('Mensaje recibido:', data);
  // { type: 'chat_message', message: {...} }
};

// Enviar mensaje
ws.send(JSON.stringify({
  type: 'chat_message',
  message: 'Hola, ¿cómo estás?'
}));
```

**Mensajes Recibidos:**

```json
{
  "type": "chat_message",
  "message": {
    "id": 15,
    "sender": {
      "id": 1,
      "first_name": "Juan",
      "last_name": "Pérez"
    },
    "content": "Hola, ¿cómo estás?",
    "timestamp": "2026-01-28T10:35:00Z"
  }
}
```

**Errores de Conexión:**

Si el chat rechaza la conexión, la acepta y la cierra enseguida con un código que dice el
motivo. El navegador recibe `onopen` y después `onclose`, con el código en `event.code`:

| Código | Motivo                                                          |
| ------ | --------------------------------------------------------------- |
| 4001   | Sin token, token inválido o vencido, o cuenta desactivada       |
| 4003   | El usuario no es parte de la orden                              |
| 4004   | La orden no existe                                              |
| 4005   | La orden está completada o cancelada                            |

- Repetir la misma conexión da el mismo resultado: con un 4001, hazlo solo con un token nuevo.
- `onopen` no basta para saber que el chat está listo: lo confirma el mensaje
  `connection_established`, el primero que recibe quien puede entrar.
- Lo que se envíe por una conexión rechazada se descarta.
- Los avisos (`connection_established` y `error`) van en el [idioma](#idioma-de-los-mensajes) con el
  que el navegador abre la conexión.

---

## 11. Códigos de Error

| Código | Significado           | Solución                             |
| ------- | --------------------- | ------------------------------------- |
| 400     | Bad Request           | Validar request body/params           |
| 401     | Unauthorized          | Token inválido/expirado, hacer login |
| 403     | Forbidden             | Sin permisos para este recurso        |
| 404     | Not Found             | Recurso no existe                     |
| 409     | Conflict              | Otra petición lo tiene ocupado (5.7)  |
| 429     | Too Many Requests     | Rate limit excedido, esperar          |
| 500     | Internal Server Error | Error del servidor, reportar          |
| 503     | Service Unavailable   | Servicio temporalmente no disponible  |

**Formato de Error:**

```json
{
  "detail": "Descripción del error",
  "field_name": ["Error específico del campo"]
}
```

---

## 12. Rate Limiting

| Endpoint                                                    | Límite                    | Periodo    | Se cuenta por     |
| ----------------------------------------------------------- | ------------------------- | ---------- | ----------------- |
| `POST /api/auth/login/`                                     | 5 contraseñas equivocadas | 15 minutos | cuenta            |
| `POST /api/auth/register/`                                  | 20 peticiones             | 1 hora     | dirección IP      |
| `POST /api/auth/password-reset/`                            | 5 peticiones              | 1 hora     | dirección IP      |
| `POST /api/auth/password-reset/`                            | 3 peticiones              | 1 hora     | correo de destino |
| `POST /api/auth/password-reset-confirm/`                    | 20 peticiones             | 1 hora     | dirección IP      |
| `POST /api/users/workers/recommend/`                        | 60 peticiones             | 1 minuto   | usuario           |
| `POST /api/users/workers/recommend/{log_id}/click/`         | 60 peticiones             | 1 minuto   | usuario           |
| `GET /api/users/workers/recommendation-analytics/`          | 30 peticiones             | 1 minuto   | usuario           |
| `GET /api/users/workers/recommendation-health/`             | 10 peticiones             | 1 minuto   | usuario           |
| `POST /api/orders/{order_id}/review/`                       | 10 peticiones             | 1 hora     | usuario           |
| `POST /api/orders/{pk}/agreements/`                         | 5 peticiones              | 1 minuto   | usuario           |
| `POST /api/intake/`                                         | 10 peticiones             | 1 minuto   | usuario           |
| `GET /api/intake/`                                          | sin límite                |            |                   |
| `POST /api/agent/conversations/`                            | 10 peticiones             | 1 minuto   | usuario           |
| `POST /api/agent/conversations/{conversation_id}/messages/` | 10 peticiones             | 1 minuto   | usuario           |
| `POST /api/knowledge/`                                      | 20 peticiones             | 1 minuto   | usuario           |
| `POST /api/knowledge/answer/`                               | 5 peticiones              | 1 minuto   | usuario           |
| `GET /api/users/admin/dashboard/`                           | 10 peticiones             | 1 minuto   | usuario           |
| `GET /api/admin/ai-quality/`                                | 30 peticiones             | 1 minuto   | usuario           |
| `GET /api/admin/ai-gateway/`                                | 30 peticiones             | 1 minuto   | usuario           |
| `GET /api/admin/ai-traces/`                                 | 60 peticiones             | 1 minuto   | usuario           |
| `GET /api/admin/ai-traces/{pk}/`                            | 60 peticiones             | 1 minuto   | usuario           |
| Los demás, con sesión                                       | 1000 peticiones           | 1 hora     | usuario           |
| Los demás, sin sesión                                       | 100 peticiones            | 1 hora     | dirección IP      |

- Las dos rutas `POST` del agente comparten contador.
- Las contraseñas equivocadas en la entrada del admin de Django (`/admin/login/`) van al mismo
  contador que las de `POST /api/auth/login/`. Allí el aviso sale en la página.
- Entrar tiene además el límite general de las peticiones sin sesión, y `/api/health/` no tiene
  ninguno.
- `core/test_rate_limits_doc.py` compara esta tabla con el código: un límite nuevo necesita su
  fila.
- La dirección IP se lee de `CF-Connecting-IP`, la cabecera que escribe Cloudflare. Quienes salen
  a internet por la misma conexión comparten contador.

**Error 429:**

```http
HTTP/1.1 429 Too Many Requests
Retry-After: 45
```

```json
{
  "detail": "Request was throttled. Expected available in 45 seconds."
}
```

`Retry-After` son los segundos que faltan, y el navegador puede leerla. El `detail` llega en
inglés en los dos idiomas: para la persona, mejor un texto propio.

---

## 13. Paginación

Endpoints que retornan listas usan paginación estándar:

**Response:**

```json
{
  "count": 150,
  "next": "http://api.../endpoint/?page=2",
  "previous": null,
  "results": [...]
}
```

**Query Parameters:**

- `page` (int): Número de página (default: 1)
- `page_size` (int): Resultados por página (default: 10, max: 100)

---

## 14. Notas Importantes

### Idioma de los mensajes

- La API contesta en el idioma de `Accept-Language`: en inglés con `en`, y en español si pide otro o no lo dice. Vale para los errores, los avisos y la `explanation` del buscador.
- Lo que escribe la gente no se traduce. La conversación con el asistente para contratar, los pasajes de la ayuda y lo que redacta un modelo van en español.
- Algunos textos están escritos en inglés y todavía no tienen español, como `Only the client can approve hours.`: llegan en inglés en los dos idiomas.
- En el chat cuenta el `Accept-Language` con el que el navegador abre el WebSocket. Una página no lo puede cambiar, así que es el idioma del navegador y no el que se elige en la web.

**Para añadir un texto**, márcalo con `_()` (con `gettext_lazy` si está fuera de una función: si no, sale siempre en español) y escribe su inglés en `locale/en/LC_MESSAGES/django.po`. Hace falta GNU gettext:

```bash
python manage.py makemessages -l en -i venv --add-location file
# En el .po: llenar los msgstr vacíos, revisar los marcados «fuzzy» (son adivinados) y quitarles la marca
python manage.py compilemessages -l en -i venv
```

Sin `-i venv`, los dos comandos reescriben también las traducciones de los paquetes instalados. `core/test_translations.py` falla si a un texto le falta el inglés o si el `.mo` no sale del `.po`.

### Idioma en Sistema de Recomendación

- **Solo español funcional actualmente**
- Parámetro `language` acepta `"es"` y `"en"`, pero inglés retorna error 400
- Razón: No hay corpus bilingüe, requiere traducción o biografías en ambos idiomas
- Ver: `docs/TECHNICAL_DECISIONS.md` TD-001

### Sinónimos (Implementados, solo español)

- El motor SÍ expande sinónimos automáticamente en el preprocesamiento
- "plomero" también busca "fontanero", "gasfiter", "tubero", etc.
- Ver el diccionario `SYNONYMS_ES` en `users/services/recommendation_engine.py`
- Nota: aunque el motor incluye sinónimos/stopwords en inglés, el endpoint
  rechaza `language="en"` (corpus solo en español). Ver TD-001.

### Campos Planos vs Detallados

- Endpoint de recomendación retorna ambos formatos
- **Usar campos planos** para UI simple: `recommendation_score`, `matched_keywords`, `explanation`
- **Usar `recommendation_details`** para análisis avanzado

---

## 15. Contacto y Soporte

**Repositorio:** https://github.com/anuarthr/FindMyWorkerBackend
**Branch principal:** `master`
**Documentación técnica:** `docs/`

**Para preguntas sobre:**

- Arquitectura ML → `docs/RECOMMENDATION_ARCHITECTURE.md`
- Decisiones técnicas (IA) → `docs/TECHNICAL_DECISIONS.md`
- Esta API → `docs/FRONTEND_API_SPEC.md` (este archivo)
