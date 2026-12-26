# El agente en la API (IA-04)

El agente que busca, compara y propone a quién contratar (`docs/HIRING_AGENT.md`) se puede usar desde
la API: con los trabajadores y las reseñas de la base, con la conversación guardada
(`docs/AGENT_MEMORY.md`) y con el modelo de la pasarela (`docs/AI_GATEWAY.md`). Cuando no hay modelo
contestan unas reglas, así que siempre hay respuesta.

Estado (2026-12-24): están los endpoints y sus pruebas, y la página en la web (`/assistant`). Nace apagado
(`HIRING_AGENT_ENABLED`). Un modelo real ha contestado dos veces por este camino, desde la página y en un
equipo local, y la segunda con la versión actual, `a6`: «Con un modelo real», más abajo.

| Fichero | Qué hace |
|---|---|
| `hiring_agent/views.py`, `serializers.py`, `urls.py` | Los endpoints |
| `hiring_agent/service.py` | Un mensaje de principio a fin, y los límites por persona y por conversación |
| `hiring_agent/gateway.py` | Quién contesta: el modelo y, si no puede, las reglas |
| `hiring_agent/toolbox.py` | Las herramientas sobre la base: el buscador y las reseñas |
| `hiring_agent/transcript.py` | Lo que vio la persona, sacado del registro de la conversación |
| `hiring_agent/plain.py` | Quita de lo que escribe el modelo las marcas de Markdown y los números internos |
| `ai_gateway/routes.py` | El reparto de la cuota del modelo |

## Los endpoints

| Petición | Qué hace |
|---|---|
| `GET /api/agent/` | Dice si el agente está encendido |
| `POST /api/agent/conversations/` | Empieza una conversación |
| `POST /api/agent/conversations/<id>/messages/` | Manda un mensaje y devuelve la respuesta |
| `GET /api/agent/conversations/<id>/` | La conversación, como la vio la persona |
| `DELETE /api/agent/conversations/<id>/` | La borra con todos sus mensajes, también si se está contestando uno |

Los campos, con ejemplos, en `docs/FRONTEND_API_SPEC.md`, sección 5.7.

- **Hace falta sesión, de cualquier rol**, como en «Cuéntame qué pasa» y como al crear una orden.
- **Apagado, solo contesta `GET /api/agent/`**: `{"available": false}`. Las otras cuatro son un 404, como
  si no existieran. La web hace esa pregunta en cada visita para saber si ofrece el agente, y un 404
  dejaría un error en el navegador de todo el mundo.
- **La conversación de otra persona contesta lo mismo que una que no existe**: el mismo 404.
- **Dos mensajes a la vez en una conversación**: el segundo recibe un 409 con `code: "busy"`.
- **No hay lista de conversaciones.** La cuenta de cliente de la demo la comparten todos los visitantes,
  y una lista le enseñaría a cada uno lo que escribieron los demás. Quien empieza una guarda su id.
- **Si el navegador deja de esperar, la respuesta se guarda igual.** Hay que volver a leer la
  conversación, no repetir el mensaje.

## Un mensaje, de principio a fin

1. Se toma la conversación, para que no se conteste otro mensaje a la vez (`store.turn`).
2. Se vuelven a leer de la base los trabajadores de los que ya se habló.
3. Se decide quién contesta, el modelo o las reglas.
4. Corre el bucle de `docs/HIRING_AGENT.md`: buscar, leer reseñas, preguntar o proponer.
5. Se apunta lo que gastó (`AgentTurnLog`, una fila por mensaje y sin el texto) y se guarda la
   conversación.

La respuesta es un texto o una propuesta con el borrador de la solicitud y de una a tres opciones. **La
propuesta no crea nada** y ninguna herramienta escribe en la base. La persona elige, y la orden se crea
con el endpoint de siempre (`POST /api/orders/`), que vuelve a comprobar al trabajador.

### Lo que pidió la persona

Hay cosas que solo cuentan las reseñas: la puntualidad, la limpieza, el buen trato y la honradez. Si la
persona pidió una, la propuesta la nombra (`quality`) y salen primero quienes la cumplen. Cada opción dice si
la cumple (`meets`) y trae la reseña que lo muestra (`review`), hasta 300 caracteres. Si nadie la cumple, o si
nadie llega a las estrellas pedidas, la propuesta lleva un aviso para la persona (`notice`).

- El modelo lee las reseñas y puede leerlas mal. El código comprueba que la cita exista, no que hable de lo
  que se pidió (`docs/HIRING_AGENT.md`). Por eso va la reseña y no solo la cita.
- Vale para toda la conversación, y cuenta lo último que se dijo. Quien quería un plomero puntual y después
  pide un pintor lo sigue queriendo puntual. Y con un mínimo de estrellas, quien no llega no se puede
  proponer mientras haya otro que sí.

### Lo que cambió desde el último mensaje

Entre un mensaje y el siguiente pueden pasar días. Si cambió la tarifa, la calificación, la verificación
o la cuenta de alguien de quien ya se habló, la propuesta se comprueba con los datos de hoy y el modelo
recibe un aviso con ellos. Sin el aviso contestaría «¿cuánto cobra?» con la tarifa que leyó aquel día.

Al volver a leer una conversación pasa lo mismo: las opciones salen con los datos de hoy, con
`available: false` si esa persona ya no puede recibir solicitudes, porque perdió la verificación o la
tarifa o porque su cuenta está desactivada. Si la cuenta se borró, deja de salir. El orden, las reseñas y el
aviso son los de aquel día.

Cada opción lleva una razón. Con `reason_kept: true` la escribió el modelo y todas sus cifras son del
trabajador. Con `false` es una frase con sus datos, que la web ya enseña aparte: así son siempre las de
las reglas, y la del modelo se cambia por ella si una cifra no cuadra, aunque haya dejado de cuadrar
después.

## Quién contesta

`source` lo dice en cada respuesta: `model`, `rules` o `guard`. Con `guard` no se le preguntó a nadie: el
mensaje solo traía órdenes para el asistente, o la conversación ya no admite más mensajes. Con `rules`,
`fallback_reason` dice por qué:

| `fallback_reason` | Qué pasó |
|---|---|
| `disabled`, `no_key`, `not_recorded` | No hay modelo: está apagado, falta la clave, o `LLM_PROVIDER=simulated`, que no tiene respuestas grabadas del agente |
| `person_limit` | Esa cuenta ya gastó sus mensajes con el modelo de las últimas 24 horas |
| `daily_limit` | Se acabó la parte del día del agente |
| `cooling_down` | No cabía en lo que quedaba del minuto, o el modelo estaba en pausa, y esperar no servía |
| `too_long` | La petición no cabe en el modelo aunque se espere. Con el presupuesto de la memoria no debería pasar |
| `step_limit` | El modelo dio seis pasos sin terminar |
| `timeout`, `rate_limited`, `http_error`, `unreachable`, `bad_response`, `invalid_output` | El modelo falló |

Si el modelo se para a mitad de un mensaje, las reglas lo terminan. Son más pobres: buscan con todo lo
que ha dicho la persona y proponen a los tres primeros, así que no entienden «ese no». Las reseñas solo las
leen si pidió algo que está en ellas, con listas de palabras. El borrador son los mensajes de la persona, sin
lo que preguntó después de ver opciones: eso era para el asistente, no para el trabajador. En los escenarios
de test completan 6 de 8 (2026-12-24), y el modelo completó 7 con `a3` (2026-12-21, `docs/HIRING_AGENT.md`).

Hay una excepción. Cuando el código duda de un veredicto sobre las reseñas, le pide al modelo que lo mire
otra vez, y esa es la llamada que más pesa. Si no hay cuota para ella, vale la propuesta que ya tenía.

## La cuota

El agente solo usa el modelo titular (`LLM_MODEL`), porque es el único que se midió con él
(`gpt-oss-20b`). El de respaldo de la pasarela queda fuera hasta que se mida.

| Límite | Valor | Dónde se cambia |
|---|---|---|
| Peticiones del titular con las que el agente para, en 24 horas | 40 de 90 | `HIRING_AGENT_DAILY_REQUEST_LIMIT` |
| Mensajes de una cuenta que contesta el modelo, en 24 horas | 8 | `HIRING_AGENT_DAILY_TURNS_PER_PERSON` |
| Mensajes y conversaciones nuevas de una cuenta, por minuto | 10 | `'agent'` en `core/settings.py` |
| Mensajes de la persona en una conversación | 50 | `MAX_MESSAGES`, en `hiring_agent/service.py` |

- **«Cuéntame qué pasa» no se queda sin peticiones.** El agente para cuando se han gastado 40 en las
  últimas 24 horas, las suyas y las de «Cuéntame qué pasa». Las otras 50 quedan para «Cuéntame qué
  pasa», y a los respaldos el agente no les pregunta. Los tokens del día se reparten en la misma
  proporción.
- **Un mensaje gasta unas dos peticiones**: 37 en los 17 mensajes de los escenarios de dev, con `a6`
  (2026-12-22). Con 40 salen unos 18 mensajes al día entre todas las cuentas. Los que piden algo que está en
  las reseñas gastaron más, de tres a cinco.
- **El límite por persona se cuenta en la base.** No vuelve a cero cuando el servidor se reinicia ni al
  borrar la conversación. La cuenta de cliente de la demo la comparten todos los visitantes, así que
  esos 8 mensajes también.
- **Una conversación llega hasta 50 mensajes de la persona.** Después, el agente contesta que hay que
  empezar otra, y la vieja se puede seguir leyendo. Cada mensaje lee el registro entero y vuelve a sacar
  sus notas, así que cuesta más cuanto más larga es: 50 ms con 50 mensajes y 204 con 300, cuando el
  registro pasa de 164 KB a 1 MB (2026-12-23, sobre `b25e23c`, con las reglas y SQLite en un equipo
  local). Render tiene mucho menos procesador y 512 MB de memoria. Además, la memoria del agente solo se
  midió hasta 51 mensajes.

### El minuto

Groq da 8.000 tokens por minuto y cada mensaje vuelve a mandar la conversación: quien escribe deprisa los
gasta en unos pocos. Las reglas, que contestarían entonces, no entienden «ese no». Por eso el agente
espera a que vuelva a haber sitio (`ai_gateway/waiting.py`):

- Solo si después queda tiempo para una respuesta entera. Son 28 segundos como mucho, para todas las
  esperas de un mensaje.
- También cuando es Groq quien contesta que no hay sitio y dice cuánto falta. Ese mensaje lo terminan las
  reglas, y el siguiente espera.
- No espera por la cuota del día ni por un modelo que está fallando.
- Espera un mensaje del agente a la vez en todo el servidor. Dos esperarían el mismo sitio, cada uno con
  una conexión a la base ocupada, así que a los demás les contestan las reglas en el acto.

Turnos en los que todas las llamadas encuentran sitio, de los 51 que suman las 8 conversaciones de guion
de `docs/AGENT_MEMORY.md`, según lo que tarda la persona en volver a escribir:

| Pausa entre mensajes | Sin esperar | Como está | Lo que tarda la respuesta más lenta |
|---:|---:|---:|---:|
| 5 s | 17 | 19 | 27 s |
| 10 s | 18 | 35 | 27 s |
| 15 s | 26 | 47 | 28,5 s |
| 20 s | 29 | 47 | 24,5 s |
| 30 s | 44 | 47 | 28,5 s |
| 60 s | 50 | 50 | 4,5 s |

El que falta con 60 segundos no cabe ni con el minuto entero: son tres llamadas, buscar, leer reseñas y
proponer, que suman 8.608 tokens con lo que se aparta para la última respuesta.

Es una estimación sin modelo (2026-12-23, con `a6`): una persona sola, y 1,5 segundos y 120 tokens por
respuesta. La cuenta está en `MinuteTests`, en `hiring_agent/tests/test_gateway.py`.

## El tiempo

La web espera 60 segundos y la conversación queda reservada 90. El modelo tiene 40 para todas sus
llamadas de un mensaje, con lo que espere por la cuota; al acabarse, contestan las reglas. Los otros 20
son para la base, el buscador y las reglas.

Medido el 2026-12-23 sobre `93a98f3`, con la espera ya en `ai_gateway/`, con el servidor real (`daphne`) en
un equipo local, SQLite y un modelo de mentira:

- Si tarda 11 segundos en cada llamada, el mensaje acaba en 40,2 segundos, con las reglas. En una medida
  anterior acabó en 37,5: depende de si al final cabe otro intento, que necesita 3 segundos.
- Si contesta que no hay cuota hasta dentro de 6 segundos, el siguiente mensaje los espera y lo contesta
  el modelo, en 10,1 segundos. Mientras tanto, el servidor sigue contestando a los demás.

En Render, que tiene mucho menos procesador, no se ha medido.

## Con un modelo real

Dos conversaciones de prueba, las mismas las dos veces: un sanitario tapado, con tres mensajes, y pintar la
sala, con dos. Desde la página, con `gpt-oss-20b`, en un equipo local y con trabajadores inventados.

| | `a3` (2026-12-23, `0c98368`) | `a6` (2026-12-24, `e566578`) |
|---|---|---|
| Peticiones | 9 | 10 |
| Tokens | 11.990 | 15.299 |
| Mensajes que terminó el modelo | 5 de 5 | 4 de 5 |
| «Mejor uno puntual» | Puso primero a quien llega tarde | Puso primero al puntual, con su reseña |

El acierto de `a6` es del código, no del modelo. El modelo leyó solo las reseñas de la más barata, que dicen
«Se demoró un poco en llegar, pero quedó perfecto», y la dio por puntual. El código rechazó la propuesta,
porque faltaban por leer las de los otros dos. En ese minuto ya no cabía otra llamada, y terminaron las reglas.

Es una pasada con cada versión: dice que el camino funciona, no cada cuánto falla.

## Lo que se guarda

- **El mensaje, como lo lee el modelo**: con los teléfonos, correos, enlaces, documentos y direcciones
  tapados (`[teléfono]`). El texto original no se guarda.
- **Se tapa lo que tiene una forma conocida, no todo** (`intake/privacy.py`). Se quedan los nombres,
  «edificio Los Corales apto 502», «carrera 5 12-34» (sin `#` ni «No.») o un fijo escrito «421 1234»
  (comprobado el 2026-12-23). La web no puede prometer que no se guarda ningún dato personal.
- **30 días desde el último mensaje.** El borrado corre cuando arranca el servidor, así que puede tardar
  un poco más. También se borra en el momento con `DELETE`, o con la cuenta.
- Queda una fila por mensaje sin el texto (`AgentTurnLog`): de quién era, quién contestó, por qué y
  cuántos tokens gastó. Sirve para el límite por persona, y no se borra con la conversación.
- Queda también una traza con los pasos del turno, sin ningún texto, durante 14 días. No dice de quién
  era, pero con acceso a la base se puede averiguar. Tampoco se borra con la conversación
  (`docs/AI_TRACES.md`).

## Las herramientas sobre la base

- **Buscar** usa el motor híbrido de la web (`RecommendationEngine`). Pide 10 y devuelve los 5 primeros
  que pueden recibir una solicitud: verificados, con la cuenta activa y con tarifa. Nadie se encuentra a
  sí mismo.
- Si el modelo eligió un oficio que las palabras no dicen («se cayó un pedazo del techo», albañilería),
  se añade a la búsqueda. Con una zona, la cercanía cuenta en el orden y nadie queda fuera por lejos.
- **Leer reseñas** devuelve las 10 más recientes de cada trabajador, las primeras de su perfil público, y
  admite hasta tres trabajadores en una llamada. El total que lee el modelo es el de esas, no el de todas.
- Las bios y las reseñas llegan al modelo con los mismos datos tapados que los mensajes.
- Estas búsquedas no se apuntan en `RecommendationLog`: las métricas del buscador son las de la web.

## Lo que falta

1. Medir `gpt-oss-120b` con el agente, para que pueda tener respaldo. Los escenarios de dev son unas 37
   peticiones, las que gastó `gpt-oss-20b`.
2. Tapar más formas de escribir una dirección o un teléfono. Es `intake/privacy.py`, que también usa
   «Cuéntame qué pasa».
