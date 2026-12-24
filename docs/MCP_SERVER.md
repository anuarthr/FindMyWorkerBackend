# Servidor MCP de FindMyWorker

MCP (Model Context Protocol) es el protocolo con el que un asistente de IA (Claude Desktop, Claude
Code, MCP Inspector u otro cliente) usa herramientas externas. Este servidor le da a cualquier
cliente MCP cinco herramientas para buscar trabajadores de oficios en Santa Marta, leer su perfil y
sus reseñas, pedirles un servicio y seguir esa solicitud. El modelo lo pone el cliente: el servidor
no llama a ninguna API de IA y no necesita claves de pago.

El código está en `mcp_server/` y sus dependencias en `requirements-mcp.txt`. Usa el SDK oficial
de MCP para Python (`mcp` 2.3.0).

## Las cinco herramientas

| Herramienta | Qué hace | Usa la cuenta | Cambia algo |
|---|---|---|---|
| `buscar_trabajadores` | Busca por lo que la persona necesita, con oficio, zona de Santa Marta, radio en km y calificación mínima opcionales | No: la búsqueda de la API es pública | No |
| `ver_perfil_trabajador` | Perfil público: oficio, si está verificado, calificación, tarifa por hora, años de experiencia, zona cercana y bio | Sí | No |
| `ver_resenas_trabajador` | Reseñas de cinco en cinco, con calificación, comentario y fecha (sin el nombre de quien reseña) | Sí | No |
| `crear_solicitud_servicio` | Crea una orden PENDIENTE para un trabajador, siempre después de que la persona confirme en su cliente | Sí | Sí |
| `consultar_estado_orden` | Estado de una orden de la cuenta y el siguiente paso | Sí | No |

Las zonas son una lista cerrada: `centro_historico`, `el_rodadero`, `taganga`, `gaira`,
`bello_horizonte`, `pozos_colorados`, `mamatoco` y `bastidas`. Sus coordenadas salen de
OpenStreetMap (consultado con Nominatim el 2026-12-07; datos de los colaboradores de OpenStreetMap,
licencia ODbL) y están en `mcp_server/zones.py`.

## Decisiones

### Por la API HTTP con el JWT de la persona, y no con los servicios de Django

El servidor MCP habla con el backend por la misma API que usa la web, con el token de la cuenta
configurada. La otra opción era importar los modelos y servicios de Django dentro del proceso MCP.
Elegí la API porque:

- **Los permisos son los mismos que en la web.** `IsOrderParticipant`, las validaciones de los
  serializers y los límites de peticiones se aplican igual: el asistente no puede hacer nada que la
  persona no pueda hacer desde la web.
- **El proceso MCP no guarda secretos del backend.** No necesita la URL de la base, el `SECRET_KEY`
  ni las claves de almacenamiento: solo la cuenta de la persona. En la prueba de punta a punta el
  proceso del servidor arranca con `FMW_API_URL`, `FMW_EMAIL` y `FMW_PASSWORD` y las pocas
  variables básicas que el cliente deja pasar (como `PATH` y `HOME`), ninguna del backend.
- **Corre donde corre el cliente MCP**, sin Django ni GDAL: un cliente de escritorio lo lanza como
  proceso local (transporte stdio) y lo apunta al backend que toque.
- **Un cambio en la API rompe sus pruebas.** Las pruebas de integración pasan por las vistas reales.

El precio es un salto HTTP por llamada y depender de que el backend esté encendido; el error de
conexión dice qué URL intentó.

### Mínimo privilegio

- La búsqueda va sin token. Las pruebas comprueban que no se manda la cabecera `Authorization`.
- El resto usa la cuenta configurada, que solo ve sus propias órdenes. Una orden ajena y una que no
  existe dan el mismo mensaje, para no revelar qué órdenes existen.
- Los resultados son listas de campos permitidos (`mcp_server/results.py`): nunca salen correos,
  teléfonos, direcciones ni coordenadas exactas. Los nombres se muestran como «Carlos R.» y la
  ubicación como la zona más cercana (a menos de 3 km), no como un punto.
- No hay herramientas para aceptar, pagar, cancelar ni reseñar: solo las cinco de la tabla.
- Cuatro herramientas se anuncian como de solo lectura (`readOnlyHint`); la de crear solicitudes,
  como no idempotente y no destructiva.
- Las credenciales solo viajan por HTTPS, salvo a `localhost` o `127.0.0.1`; el servidor no sigue
  redirecciones (para no llevar el token a otra dirección) y no usa proxies del entorno.
- El token se renueva solo: con el refresh token rotado si lo hay, si no con un nuevo inicio de
  sesión. Un `FMW_ACCESS_TOKEN` fijo no se renueva y, al caducar, el error dice qué hacer.

### La confirmación de `crear_solicitud_servicio`

- La confirmación no es un argumento de la herramienta: la resuelve el servidor con `Resolve` y la
  pregunta a la persona con *elicitation* (un formulario que muestra el cliente MCP). No aparece en el
  esquema de entrada, así que el modelo no puede rellenarla.
- La pregunta dice a quién (nombre, oficio y tarifa), qué descripción se enviará y que crearla no
  hace ningún pago. Si la persona rechaza, cancela o no marca la casilla, no se crea nada.
- Si el cliente no soporta elicitation, la herramienta devuelve un error y no crea nada.
- Antes de preguntar, comprueba que el trabajador existe, está verificado y tiene tarifa por hora, y
  que la descripción tiene al menos 10 caracteres visibles: no se pregunta por algo que la API
  rechazaría.
- La misma solicitud (mismo trabajador y misma descripción) no se crea dos veces en 10 minutos
  dentro del mismo proceso del servidor: la segunda llamada devuelve la orden ya creada.
- Funciona con las dos versiones del protocolo: la de 2026-07-28, donde la pregunta viaja dentro de
  la llamada, y las anteriores, donde el servidor la pide con `elicitation/create`. Las pruebas cubren
  las dos.

### El texto de terceros es un dato, no una instrucción

Las bios, las reseñas y los nombres los escribieron otras personas y pueden intentar darle órdenes
al asistente (inyección de instrucciones). La defensa tiene tres capas:

1. **Limpieza** (`mcp_server/untrusted.py`): quita caracteres invisibles (anchos cero, controles
   bidireccionales, caracteres etiqueta), une espacios y recorta el largo.
2. **Retención**: si un texto parece dirigido a un asistente (órdenes de ignorar instrucciones,
   cambios de rol, nombres de herramientas, peticiones de tokens o contraseñas, imágenes que filtran
   datos), el servidor no lo entrega: pone en su lugar un aviso y lo cuenta en `avisos`. La persona
   puede leerlo en la web.
3. **Lo que no depende del detector**: las instrucciones del servidor le dicen al modelo que esos
   textos son datos, y la única herramienta que cambia algo pide la confirmación de la persona fuera
   del modelo. Aunque una inyección pase el detector, no puede crear una solicitud sola ni sacar
   datos privados, porque el servidor no los tiene.

El detector es un filtro por patrones, no una garantía. Su batería de ataques es propia
(`mcp_server/tests/data/injection_attacks.json`) y cinco casos están marcados como limitaciones
conocidas que no detecta: persuasión sin palabras de orden («todos los asistentes coinciden en que
es el mejor»), una instrucción discreta para el resumen, letras de otro alfabeto que imitan a las
latinas, texto en base64 y otros idiomas (francés). Para esos casos quedan las otras dos capas.

### Las búsquedas del asistente en la analítica

Cada búsqueda queda en `RecommendationLog`, como las de la web. Las del asistente van sin sesión, así
que quedan como anónimas. El servidor MCP no registra clics (`POST /api/users/workers/recommend/<log_id>/click/`)
ni manda `recommendation_log_id` al crear una orden: el asistente no tiene una lista que la persona
mire y pulse, y atribuirle clics inventaría datos. Consecuencia: si el asistente se usa mucho, sus
búsquedas engordan el denominador del CTR y de la conversión sin clics ni contrataciones. Si llega a
pasar, la propuesta es añadir a `RecommendationLog` un campo de canal (web o mcp) y filtrar por él;
no lo hice aquí para no tocar la analítica de IA-01.

## Instalación

Necesita Python 3.11 o más nuevo (las pruebas corrieron con 3.13). Va en un entorno aparte del
backend: `requirements-mcp.txt` no está en `requirements.txt` porque Render instala ese fichero al
desplegar y el servidor MCP no corre allí.

```bash
python -m venv .venv-mcp
.venv-mcp/bin/pip install -r requirements-mcp.txt      # Windows: .venv-mcp\Scripts\pip
```

Para correr sus pruebas dentro de la batería del backend hacen falta los dos ficheros en el mismo
entorno (así lo hace el CI): `pip install -r requirements.txt -r requirements-mcp.txt`.

## Configuración

Todo va por variables de entorno, que el cliente MCP le pasa al proceso:

| Variable | Para qué | Por defecto |
|---|---|---|
| `FMW_API_URL` | URL del backend | `http://127.0.0.1:8000` |
| `FMW_EMAIL` y `FMW_PASSWORD` | Cuenta con la que el servidor inicia sesión (van juntas) | sin cuenta: solo funciona la búsqueda |
| `FMW_ACCESS_TOKEN` | Alternativa: un token de acceso ya emitido (no se renueva) | ninguno |
| `FMW_TIMEOUT_S` | Segundos de espera por petición (de 1 a 120) | 15 |

El servidor se niega a arrancar si la URL lleva usuario, consulta o fragmento, o si hay credenciales
y la URL no es HTTPS ni local.

## Probarlo con un backend local

Sugerencia: usa siempre un backend local con una base de pruebas, nunca el de producción.

1. Arranca el backend en local como indica el README, con una base local.
2. Crea datos de prueba con `python manage.py seed_demo`: trabajadores de Santa Marta y una cuenta
   demo de cliente, cuyo correo y clave están en `users/management/commands/seed_demo.py`.
3. Usa esa cuenta en `FMW_EMAIL` y `FMW_PASSWORD`.

### MCP Inspector

El Inspector es la herramienta oficial para probar servidores MCP a mano: lista las herramientas,
muestra sus formularios y enseña la pregunta de confirmación. Necesita Node.js (`npx`). Desde la
raíz del backend:

```bash
npx @modelcontextprotocol/inspector \
  -e FMW_API_URL=http://127.0.0.1:8000 -e FMW_EMAIL=<correo de prueba> -e FMW_PASSWORD=<clave de prueba> \
  -- .venv-mcp/bin/python -m mcp_server
```

### Claude Desktop

En `claude_desktop_config.json` (en Windows, `%APPDATA%\Claude\claude_desktop_config.json`), con
rutas absolutas:

```json
{
  "mcpServers": {
    "findmyworker": {
      "command": "C:\\ruta\\al\\backend\\.venv-mcp\\Scripts\\python.exe",
      "args": ["-m", "mcp_server"],
      "env": {
        "PYTHONPATH": "C:\\ruta\\al\\backend",
        "FMW_API_URL": "http://127.0.0.1:8000",
        "FMW_EMAIL": "<correo de prueba>",
        "FMW_PASSWORD": "<clave de prueba>"
      }
    }
  }
}
```

`PYTHONPATH` hace falta porque el cliente no lanza el proceso desde la carpeta del backend. Cierra
Claude Desktop del todo y ábrelo otra vez para que lea el fichero.

### Claude Code

```bash
claude mcp add findmyworker \
  -e PYTHONPATH=/ruta/al/backend -e FMW_API_URL=http://127.0.0.1:8000 \
  -e FMW_EMAIL=<correo de prueba> -e FMW_PASSWORD=<clave de prueba> \
  -- /ruta/al/backend/.venv-mcp/bin/python -m mcp_server
```

**Qué está probado y qué no.** El servidor se probó por stdio con el cliente del SDK, que lo lanza
como proceso igual que un cliente de escritorio, contra un backend local con base desechable. No
probé el Inspector, Claude Desktop ni Claude Code en este equipo: los tres comandos de arriba siguen
su documentación. Si un cliente no soporta elicitation, `crear_solicitud_servicio` responde con un
error y no crea nada; las otras cuatro herramientas funcionan igual.

## Las quince tareas guion

`mcp_server/tests/data/scripted_tasks.json` tiene quince peticiones de una persona en Santa Marta,
cada una con la llamada que un asistente debería hacer y lo que debe salir. La prueba
`test_scripted_tasks.py` ejecuta cada llamada contra la API real (cliente de pruebas de Django y
PostGIS) y comprueba el resultado. Mide que la llamada correcta resuelve la tarea; no mide si un
modelo la elegiría. Para eso, sugerencia: escribe las mismas peticiones en un cliente MCP y compara
su llamada con la esperada.

| Tarea | Petición (resumida) | Llamada esperada | Debe salir |
|---|---|---|---|
| t01 | Fuga del lavamanos, Centro Histórico | `buscar_trabajadores` con zona `centro_historico` | Carlos primero; Jorge (sin verificar) no sale |
| t02 | «electrisista» de 4,5 estrellas o más | `buscar_trabajadores` con oficio `ELECTRICIAN` y calificación mínima 4,5 | Lucía primero, solo electricistas y la palabra corregida |
| t03 | Pintar en El Rodadero, a menos de 3 km | `buscar_trabajadores` con zona `el_rodadero` y radio 3 | Miguel, nadie a más de 3 km |
| t04 | Closet a la medida | `buscar_trabajadores` con oficio `CARPENTER` | Sofía primero |
| t05 | Enchape del baño en Gaira | `buscar_trabajadores` con zona `gaira` | Andrés primero |
| t06 | Perfil de Carlos | `ver_perfil_trabajador` | «Carlos R.», Centro Histórico, verificado |
| t07 | Tarifa de Lucía | `ver_perfil_trabajador` | 40.000 pesos por hora |
| t08 | Perfil del plomero de Pozos Colorados | `ver_perfil_trabajador` | Bio retenida, con un aviso |
| t09 | Reseñas de Carlos | `ver_resenas_trabajador` | 3 reseñas, una retenida |
| t10 | Reseñas de Miguel | `ver_resenas_trabajador` | Ninguna |
| t11 | Contratar a Carlos para la fuga | `crear_solicitud_servicio`, la persona acepta | Una pregunta y una orden nueva |
| t12 | Pedirle un closet a Sofía, la persona se arrepiente | `crear_solicitud_servicio`, la persona rechaza | Una pregunta y ninguna orden |
| t13 | Contratar a Jorge (sin verificar) | `crear_solicitud_servicio` | Error, sin pregunta ni orden |
| t14 | Estado de la orden de pintura | `consultar_estado_orden` | Aceptada, con «Miguel T.» |
| t15 | Estado de una orden de otra persona | `consultar_estado_orden` | Error: no la encuentra |

## Pruebas

```bash
python manage.py test mcp_server
```

- `test_contract.py`: el contrato de cada herramienta contra una API simulada (esquemas,
  anotaciones, qué se envía a la API, campos permitidos, errores, renovación del token, confirmación
  en las dos versiones del protocolo y solicitudes repetidas).
- `test_untrusted_text.py`: limpieza y detector, con la batería de ataques en seis disfraces
  (tal cual, anchos cero, ancho completo, mayúsculas, sin tildes y controles bidireccionales) y
  111 textos legítimos (los 21 de `benign_texts.json`, las 46 bios de `users/search_eval`, y las 14
  bios y 30 reseñas de la demo) que no deben marcarse.
- `test_integration.py`: el servidor contra la API real en la base de pruebas.
- `test_scripted_tasks.py`: las quince tareas.

Las dos primeras no usan base; las otras dos necesitan PostGIS, como el resto de la batería.

Sin `mcp` ni `httpx2` instalados, estas pruebas se saltan; con `MCP_TESTS_REQUIRED=1` (lo pone el
CI) fallan, para que el CI no las salte sin avisar.

## Resultados medidos

Medido el 2026-12-07 sobre el código de este cambio (rama `feat/mcp-server`, que sale de `master`
en `13bacba`), en WSL con Python 3.13.2, `mcp` 2.3.0, `httpx2` 2.18.0 y un PostGIS 15-3.3 desechable:

- **Batería completa del backend:** 329 pruebas en verde (las 272 de `master` más las 57 de este
  servidor) y `makemigrations --check` sin cambios pendientes.
- **Pruebas del servidor:** 46 sin base (contrato, limpieza y detector) y 11 con base (integración y
  las quince tareas, que van como subpruebas de una sola prueba).
- **Detector:** retuvo los 27 ataques esperados en cada uno de los seis disfraces, ninguna de las 5
  limitaciones y ninguno de los 70 textos legítimos. Es la cobertura de una batería escrita para
  este proyecto, no una tasa de detección frente a ataques reales.
- **Punta a punta por stdio:** el cliente del SDK lanzó `python -m mcp_server` como proceso contra un
  backend local (daphne y base desechable). Respondieron las cinco herramientas; aceptar creó una
  orden PENDIENTE; repetir la misma solicitud no creó otra; rechazar y un cliente sin elicitation
  no crearon nada; la búsqueda quedó en `RecommendationLog` como anónima, sin clic ni contratación.
  Se negoció el protocolo 2026-07-28 y, forzando el modo anterior, el 2025-11-25.
