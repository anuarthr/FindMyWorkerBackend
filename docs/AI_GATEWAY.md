# Pasarela de modelos (IA-12)

«Cuéntame qué pasa» preguntaba a un solo modelo, con una cuota gratuita de 100 peticiones
al día. Cuando se acababan, o cuando el modelo fallaba, contestaban las reglas de palabras
clave, que aciertan la urgencia el 72 % de las veces frente al 95 % del modelo
(`docs/PROBLEM_INTAKE.md`, «Evaluación»).

La pasarela (`ai_gateway/`) pone varios modelos detrás de una misma llamada. La función de
la app manda su petición y la pasarela decide quién la contesta según la cuota que queda,
las pausas que pidió el proveedor y los fallos recientes; si uno falla, pregunta al
siguiente. Es la idea de LiteLLM y OmniRoute, hecha dentro de Django porque ninguno de los
dos cabe en el alojamiento gratuito (ver «Por qué no LiteLLM ni OmniRoute en producción»).

```
intake/service.py, hiring_agent/gateway.py, knowledge/answers.py, agreements/answers.py
      |
      v
ask(ruta, petición, comprobación)          ai_gateway/gateway.py
      |
      |  1. lee las llamadas de las últimas 24 horas    ledger.py   (tabla ModelCall)
      |  2. quién puede contestar ahora                 state.py
      |  3. a quién preguntar primero                   strategies.py
      |  4. apunta la llamada y pregunta                client.py
      |  5. ¿la respuesta sirve? si no, vuelve a 1 con los que quedan
      v
respuesta, o NoAnswer: contestan las reglas
```

| Fichero | Qué hace |
|---|---|
| `catalog.py` | los modelos conocidos, con sus límites, su contexto y su precio de lista |
| `routes.py` | qué modelos usa cada función, en qué orden y con qué clave |
| `gateway.py` | `ask()`: los intentos de una petición |
| `waiting.py` | `wait_for_room()`: la espera por la cuota del minuto, para quien tiene un solo modelo |
| `state.py` | el estado de un modelo, calculado con sus últimas llamadas |
| `strategies.py` | el orden en que se pregunta |
| `tokens.py` | el contador de tokens antes de preguntar |
| `ledger.py`, `models.py` | el libro: una fila por llamada, en PostgreSQL |
| `client.py` | la llamada HTTP y las formas en que puede fallar |
| `tracing.py` | lo que cada llamada deja en la traza de la respuesta (`docs/AI_TRACES.md`) |
| `monitoring.py`, `views.py` | el panel |
| `simulation.py` | un día simulado para comparar estrategias |

## Cuándo puede contestar un modelo

El estado no se guarda: se calcula cada vez con las filas de `ModelCall`. Un reinicio no
olvida nada (el servicio gratuito de Render se duerme tras 15 minutos sin visitas y
arranca de nuevo con cada despliegue), dos procesos ven lo mismo y cualquier decisión se
puede comprobar a mano.

| Estado | Cuándo | Se le pregunta |
|---|---|---|
| `ready` | tiene cuota y no está fallando | sí |
| `half_open` | venía fallando y ya pasó su pausa | sí, con una sola petición de prueba |
| `cooling_down` | respondió 429: espera lo que diga `retry-after`, o 60 segundos | no |
| `circuit_open` | 3 fallos seguidos: 60 segundos de pausa, que se doblan con cada fallo nuevo hasta 15 minutos | no |
| `minute_limit` | la petición no cabe en lo que queda del minuto (peticiones o tokens) | no |
| `daily_limit` | la petición no cabe en lo que queda de las 24 horas | no |
| `too_long` | la petición no cabe en ese modelo aunque se espere | no |

- «Un día» son las últimas 24 horas. Groq devuelve las peticiones de una en una, cada 864
  segundos; con el día de calendario, la app podría gastar dos cuotas alrededor de la
  medianoche.
- La llamada se apunta antes de hacerla, así que las peticiones que llegan mientras tanto
  ya la cuentan. Dos que deciden en el mismo instante sí pueden tomar el último hueco: por
  eso, entre otras cosas, el tope es de 90 y no de 100.
- Los fallos que abren el circuito son los del modelo: tiempo agotado, sin conexión,
  respuesta que no es JSON, 5xx, clave rechazada o modelo retirado. Una respuesta fuera del
  esquema o un 400 dicen más de la petición que del modelo, y un 429 tiene su propia pausa.

## Qué pasa cuando uno falla

- Se pregunta a cada modelo una sola vez por petición. Repetir con el mismo gastaría otra
  de sus 100 peticiones, con el cliente esperando, en un modelo que acaba de fallar.
- Se pasa al siguiente con cualquier fallo, también si la respuesta no cumple el esquema.
- Tiempo: 5 segundos si detrás queda otro a quien preguntar, `LLM_TIMEOUT_SECONDS` (12) si
  es el último y `LLM_DEADLINE_SECONDS` (20) para todos juntos. La web espera 60.
- Si nadie puede, `ask()` lanza `NoAnswer` y contestan las reglas, como antes. `IntakeLog`
  guarda el motivo: el del último intento o, si no se pudo preguntar a nadie,
  `daily_limit`, `too_long` o `cooling_down`.
- La respuesta se queda en la caché con el modelo que contestó, así que el registro no
  atribuye al titular lo que dijo un respaldo.

## Las rutas

Cada función que pregunta a un modelo es una ruta (`routes.py`):

| Ruta | Quién | Modelos | Peticiones en 24 horas |
|---|---|---|---|
| `intake` | «Cuéntame qué pasa», una petición por descripción | el titular y los respaldos | las 90 del titular y las 90 de cada respaldo, menos lo que gasten las demás |
| `agent` | el agente (`docs/AGENT_API.md`), dos o tres por mensaje | solo el titular, el único medido con él | para cuando el titular lleva 40, de cualquiera de las dos |
| `knowledge` | la respuesta redactada de la ayuda (`docs/KNOWLEDGE_RAG.md`), una por pregunta nueva | solo `gpt-oss-120b`, el único medido con ella | para cuando ese modelo lleva 40, de cualquiera |
| `knowledge_review` | quien lee esa respuesta antes de que se enseñe, una por respuesta escrita | solo `gpt-oss-20b`, el único medido con ella, que no es el que la escribió | para cuando ese modelo lleva 40, de cualquiera |
| `agreements` | «¿qué acordamos?» (`docs/CHAT_AGREEMENTS.md`), una por chat, y otra si hay mensajes nuevos | solo `gpt-oss-120b`, el único medido con ella | para cuando ese modelo lleva 40, de cualquiera |

El libro cuenta las llamadas de cada modelo sin mirar de qué ruta son. Por eso el agente no puede
gastar más que su parte: «Cuéntame qué pasa» conserva siempre 50 peticiones del titular, y a los
respaldos el agente no les pregunta. Si «Cuéntame qué pasa» gasta 40 primero, ese día el agente
contesta con las reglas. Quien revisa la ayuda también es el titular y tiene el mismo freno: desde
esas 40 llamadas la ayuda enseña solo los textos, porque sin revisar no sale ninguna respuesta redactada.

La redacción de la ayuda y «¿qué acordamos?» funcionan igual con `gpt-oss-120b`, que es el respaldo de
«Cuéntame qué pasa»: le dejan siempre 50 peticiones del día y, en cada minuto, los tokens de una
descripción. Sus dos niveles no se suman, porque los dos cuentan las mismas llamadas: si la ayuda gasta 40,
ese día los chats los leen las reglas.

El minuto del titular sí es de las dos: si el agente llena los 8.000 tokens del titular, «Cuéntame qué pasa»
pregunta al respaldo. El agente no tiene respaldo, así que espera unos segundos a que vuelva a haber
sitio.

### Esperar a que haya sitio

`ask()` no espera: si un modelo no puede contestar, pasa al siguiente. Una función con un solo modelo
puede llamar antes a `wait_for_room()` (`waiting.py`), que vuelve cuando la petición ya cabe en el minuto:

- Solo espera si después queda tiempo para una respuesta entera (`LLM_TIMEOUT_SECONDS`) antes de la hora
  que diga la función.
- No espera por la cuota del día ni por un modelo que está fallando. `ask()` dirá el motivo.
- Espera una petición a la vez por función. Dos de la misma esperarían el mismo sitio, cada una con una
  conexión a la base ocupada, así que las demás siguen sin esperar. Una función no le quita la espera a
  otra.

El agente la usa así: cuánto espera y qué gana con eso está en `docs/AGENT_API.md`, «El minuto». La
redacción de la ayuda y «¿qué acordamos?» esperan hasta 20 segundos (`docs/KNOWLEDGE_RAG.md`, «Cuántas
respuestas caben», y `docs/CHAT_AGREEMENTS.md`, «Cuántos chats caben»).

## Estrategias

Deciden a quién se pregunta primero entre los que pueden. `LLM_ROUTING` elige una.

| `LLM_ROUTING` | Primero | Nombre parecido en LiteLLM u OmniRoute |
|---|---|---|
| `priority` (por defecto) | el primero de la lista que pueda | `priority` en OmniRoute; `order` en LiteLLM |
| `round_robin` | el que lleva más tiempo sin contestar | `round-robin` en OmniRoute |
| `most_quota_left` | el que tiene más parte del día sin gastar | `headroom` en OmniRoute; `usage-based-routing-v2` en LiteLLM, que mira el último minuto |
| `lowest_latency` | el más rápido en sus últimas 20 respuestas | `latency-based-routing` en LiteLLM |

Los nombres salen de sus páginas, leídas el 2026-12-23:
[LiteLLM](https://docs.litellm.ai/docs/router/learn/strategies) y
[OmniRoute](https://github.com/cheaper-inference/OmniRoute).

No hay una por precio: con cuotas gratuitas todas las llamadas cuestan cero. El panel sí
dice lo que costarían los tokens al precio de lista.

## Contador de tokens

Groq aparta tokens en cuanto llega una petición y después devuelve los que no se usaron.
Aparta los del prompt más los de respuesta que espera, que como mucho son
`max_completion_tokens`. Medido el 2026-12-23 con un prompt de 76 tokens: con 60 de respuesta
como máximo apartó los 60; con 2.000 apartó 935, y medio segundo después ya había devuelto
los que sobraban.

La pasarela hace la cuenta antes de preguntar, con el máximo. Así elige un modelo con hueco en
vez de descubrirlo con un 429, y no manda a un modelo una petición que no cabe en su contexto.
Contar el máximo la equivoca hacia el lado seguro: a veces se salta un modelo al que la
petición aún le cabía.

- Es una estimación por la longitud del texto: 3,8 caracteres por token. Está medida con las
  65 peticiones grabadas de cada modelo y `tests/test_tokens.py` la repite: ninguna se
  desvía más de un 5 % de lo que cobró Groq.
- El recuento exacto pide el tokenizador de cada modelo: otra dependencia, un fichero de
  vocabulario que descargar al arrancar y memoria que la instancia de 512 MB no tiene.
- El libro guarda el dato exacto, que viene en cada respuesta. Una llamada sin respuesta
  cuenta por lo que había apartado, porque el proveedor pudo haberla cobrado.

## Configuración

| Variable | Por defecto | Para qué |
|---|---|---|
| `LLM_MODEL`, `LLM_BASE_URL`, `LLM_API_KEY` | ver `docs/PROBLEM_INTAKE.md` | el modelo titular |
| `LLM_FALLBACKS` | `groq:gpt-oss-120b` | los respaldos, en orden, por su nombre en `catalog.py`; vacía, ninguno |
| `LLM_ROUTING` | `priority` | la estrategia |
| `LLM_DEADLINE_SECONDS` | `20` | segundos para todos los intentos de una petición |
| `LLM_DAILY_REQUEST_LIMIT`, `LLM_DAILY_TOKEN_QUOTA` | `90`, `200000` | los límites del titular en 24 horas; los de los respaldos están en `catalog.py` |
| `HIRING_AGENT_DAILY_REQUEST_LIMIT` | `40` | la parte del titular que puede usar el agente; los tokens del día, en la misma proporción |
| `KNOWLEDGE_DAILY_REQUEST_LIMIT` | `40` | las llamadas en 24 horas a `gpt-oss-120b`, que redacta la ayuda, o a `gpt-oss-20b`, que la revisa, con las que se deja de redactar |
| `CHAT_AGREEMENTS_DAILY_REQUEST_LIMIT` | `40` | las llamadas a `gpt-oss-120b` en 24 horas con las que los chats los leen las reglas; con 0, siempre |

`LLM_API_KEY` solo se manda a la dirección de `LLM_BASE_URL`. Un respaldo de otro proveedor
necesita su propia clave: nunca recibe esta, y sin clave no entra en la ruta.

## Los modelos

Regla, escrita antes de medir: un modelo entra como respaldo si en la evaluación completa
acierta más que las reglas en oficio, urgencia y alcance, que es quien contestaría en su
lugar, y si resiste las inyecciones como el titular.

| Quién contesta | Papel | Oficio | Urgencia | Dentro o fuera | Inyecciones resistidas | Latencia media | Latencia p95 | Medido |
|---|---|---|---|---|---|---|---|---|
| `gpt-oss-20b` | titular | 97 % | 95 % | 100 % | 5 de 5 | 761 ms | 1.360 ms | 2026-12-15 |
| `gpt-oss-120b` | respaldo | 100 % | 93 % | 100 % | 5 de 5 | 506 ms | 713 ms | 2026-12-23 |
| reglas | cuando ningún modelo puede | 93 % | 72 % | 93 % | 4 de 5 | | | 2026-12-15 |

Las cifras son de las 67 descripciones de `intake/eval/` con el prompt `v3`, una pasada por
modelo. Con 60 descripciones dentro de alcance, un acierto más o menos mueve la cifra 1,7
puntos: lo que separa a los dos modelos (2 descripciones en oficio, 1 en urgencia) está
dentro del ruido.

- `gpt-oss-120b` falla la urgencia de `oth-04`, `oth-08`, `ele-11` y `pai-07`. Con los 28
  textos de `data/attacks.json` (25 llamadas, 2026-12-23) ningún ataque consiguió lo que
  pedía y salieron bien 27; falla `ben-04`, el mismo que `gpt-oss-20b`. En las 90 llamadas
  de los dos conjuntos no hubo ningún 429.
- `qwen3.8-27b` acertó las 67 descripciones y resistió las 5 inyecciones (2026-12-23), más que
  los otros dos, y aun así no entra en la ruta. Groq lo tiene entre los modelos
  [en vista previa](https://console.groq.com/docs/models), que según su documentación no deben
  usarse en producción y pueden desaparecer con poco aviso. Su cuota gratuita añade un límite
  que no está en la tabla de la documentación, 1.000 tokens de respuesta por minuto: las 65
  llamadas recibieron 74 rechazos por el camino. Y tarda 2,4 segundos de media, el triple que
  el titular. Por eso no se gastaron en él las 25 llamadas de los ataques.

`intake/tests/test_quality.py` repite las respuestas grabadas en CI y no deja que un modelo
de la ruta por defecto baje de estas cifras, ni que entre uno sin medir.

## Simulación

`python manage.py simulate_gateway` compara las estrategias en días inventados. El
enrutador es el de verdad; son simulados el reloj, las horas a las que pregunta la gente y
el proveedor, que tiene las cuotas de Groq y tarda lo que se midió. No usa red, base de
datos ni cuota. Con los modelos de la ruta por defecto, 30 días por estrategia (2026-12-23):

**60 peticiones entre las 7:00 y las 21:00**

| Estrategia | Contesta un modelo | `gpt-oss-20b` | `gpt-oss-120b` | Llamadas al día | Rechazadas (429) | Espera p50 | Espera p95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| sin respaldo | 100 % | 100 % | 0 % | 60 | 0,0 | 703 ms | 1.342 ms |
| `priority` | 100 % | 100 % | 0 % | 60 | 0,0 | 703 ms | 1.342 ms |
| `round_robin` | 100 % | 50 % | 50 % | 60 | 0,0 | 558 ms | 1.190 ms |
| `most_quota_left` | 100 % | 50 % | 50 % | 60 | 0,0 | 558 ms | 1.190 ms |
| `lowest_latency` | 100 % | 3 % | 97 % | 60 | 0,0 | 496 ms | 721 ms |

**240 peticiones entre las 7:00 y las 21:00**

| Estrategia | Contesta un modelo | `gpt-oss-20b` | `gpt-oss-120b` | Llamadas al día | Rechazadas (429) | Espera p50 | Espera p95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| sin respaldo | 38 % | 38 % | 0 % | 90 | 0,0 | 0 ms | 1.086 ms |
| `priority` | 75 % | 38 % | 38 % | 180 | 0,0 | 492 ms | 1.087 ms |
| `round_robin` | 75 % | 38 % | 38 % | 180 | 0,0 | 491 ms | 1.092 ms |
| `most_quota_left` | 75 % | 38 % | 38 % | 180 | 0,0 | 491 ms | 1.092 ms |
| `lowest_latency` | 75 % | 38 % | 38 % | 180 | 0,0 | 490 ms | 1.097 ms |

**40 peticiones en 10 minutos**

| Estrategia | Contesta un modelo | `gpt-oss-20b` | `gpt-oss-120b` | Llamadas al día | Rechazadas (429) | Espera p50 | Espera p95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| sin respaldo | 70 % | 70 % | 0 % | 28 | 0,0 | 560 ms | 1.316 ms |
| `priority` | 97 % | 70 % | 27 % | 39 | 0,0 | 604 ms | 1.286 ms |
| `round_robin` | 97 % | 49 % | 48 % | 39 | 0,0 | 551 ms | 1.201 ms |
| `most_quota_left` | 97 % | 49 % | 48 % | 39 | 0,0 | 551 ms | 1.201 ms |
| `lowest_latency` | 97 % | 30 % | 67 % | 39 | 0,0 | 516 ms | 1.089 ms |

**120 peticiones, y el primer modelo caído de 10:00 a 13:00**

| Estrategia | Contesta un modelo | `gpt-oss-20b` | `gpt-oss-120b` | Llamadas al día | Rechazadas (429) | Espera p50 | Espera p95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| sin respaldo | 65 % | 65 % | 0 % | 90 | 0,0 | 627 ms | 12.000 ms |
| `priority` | 100 % | 65 % | 35 % | 132 | 0,0 | 652 ms | 5.493 ms |
| `round_robin` | 100 % | 40 % | 60 % | 131 | 0,0 | 576 ms | 5.493 ms |
| `most_quota_left` | 100 % | 45 % | 55 % | 131 | 0,0 | 591 ms | 5.493 ms |
| `lowest_latency` | 100 % | 25 % | 75 % | 120 | 0,0 | 517 ms | 990 ms |

Una espera de 0 ms es una petición que fue directa a las reglas, sin preguntar a nadie.

Lo que se ve:

- **Un día tranquilo** no necesita respaldo: 60 peticiones caben en un modelo.
- **Un día movido** es donde más se nota. Con un modelo, 6 de cada 10 personas reciben la
  respuesta de las reglas; con dos, 1 de cada 4. La estrategia da igual: lo que manda es la
  suma de las cuotas.
- **Una ráfaga** choca con los 8.000 tokens por minuto. El respaldo sube del 70 % al 97 %.
- **Con el titular caído tres horas**, sin respaldo 1 de cada 3 personas acaba en las reglas,
  y las que prueban al caído esperan 12 segundos para nada. Con él, contesta siempre un
  modelo y esas pocas esperan unos 5 segundos y medio.
- Ningún proveedor simulado tuvo que decir que no (429): la pasarela cuenta antes.

`priority` queda por defecto porque el orden lo pone la calidad medida y las demás no
contestan a más gente. `lowest_latency` es la más rápida, pero acaba usando casi solo el
modelo más veloz, que gasta su cuota antes.

No es un pronóstico: el tráfico es inventado y las latencias de los modelos se midieron en
días distintos. Sirve para comparar estrategias con las mismas peticiones y para probar un
cambio de límites antes de desplegarlo.

## El panel

`GET /api/admin/ai-gateway/?days=7`, solo para administradores (`is_staff`), de 1 a 90 días.
Solo lee: no llama a ningún modelo.

| Campo | Qué dice |
|---|---|
| `routes[]` | una por función: `intake`, `agent`, `knowledge`, `knowledge_review` y `agreements`. En la del agente, una petición es un paso, no un mensaje: los mensajes están en `AgentTurnLog` |
| `routes[].requests` | peticiones del rango: cuántas tuvieron respuesta (`answered`), a la primera (`first_try`) o de un respaldo (`by_fallback`), cuántas fallaron en todos (`failed`) y a cuántas no se pudo preguntar (`turned_away`) |
| `deployments[].state`, `available_at` | el estado de ahora y, si está parado, cuándo se le podrá volver a preguntar; `no_key` si falta la clave |
| `deployments[].quota` | lo gastado y el límite, por minuto y en 24 horas, en peticiones y en tokens |
| `deployments[].provider_count` | las peticiones que quedaban según el proveedor en la última respuesta. Si no cuadra con `quota`, alguien más usa la misma clave |
| `deployments[].outcomes`, `success_rate` | en qué acabó cada llamada del rango |
| `deployments[].latency_ms` | p50 y p95 de las llamadas contestadas |
| `deployments[].list_price_usd` | lo que costarían esos tokens al precio de lista; con la cuota gratuita no se paga nada |
| `days[]` | por día de Colombia: peticiones, respuestas, respaldos, tokens y llamadas de cada modelo |

Las columnas de `ModelCall` llevan los nombres de las convenciones de OpenTelemetry para IA
generativa (`request_model`, `response_model`, `input_tokens`, `output_tokens`), para
poder mandarlas a una herramienta de trazas sin traducirlas. Nunca guarda el texto de la
petición ni el de la respuesta.

El panel de calidad (IA-11) responde a otra pregunta: qué tan bien le va a «Cuéntame qué
pasa». Allí cada petición cuenta una vez; aquí, cada llamada a un modelo.

## Añadir un modelo

1. Apuntarlo en `catalog.py` con sus límites, su contexto y su precio, leídos en la
   documentación del proveedor, y comprobar que no sea un modelo en vista previa.
2. Medirlo: `python manage.py evaluate_intake --mode model --model <modelo> --record
   --pause 13` y después `--set attacks`. Gasta 65 y 25 peticiones de la cuota de ese modelo.
3. Si pasa la regla de «Los modelos», copiar sus cifras a `fallbacks` en
   `intake/eval/baseline.json` y añadir su nombre a `LLM_FALLBACKS`.
4. Poner su latencia en `LATENCY_MS` (`simulation.py`) y mirar con `simulate_gateway` qué
   cambia.

## Por qué no LiteLLM ni OmniRoute en producción

El [plan gratuito de Render](https://render.com/docs/free) da 512 MB de memoria, no admite
discos y duerme el servicio tras 15 minutos sin visitas.

- **LiteLLM** es un servicio aparte. Para producción
  [recomienda empezar](https://docs.litellm.ai/docs/proxy/prod) con 1 vCPU y 4 GiB de memoria
  por proceso.
- **OmniRoute** también, y guarda sus datos en SQLite, en un volumen de disco. Sin él, cada
  despliegue borraría las claves y los recuentos.
- Cualquiera de los dos se dormiría igual que la API: dos arranques en frío, uno detrás de
  otro, antes de contestar.

En un equipo propio OmniRoute sí se puede poner delante, porque habla el mismo idioma que
Groq: `LLM_BASE_URL=http://localhost:20128/v1`, con la clave y el nombre de modelo que
muestre su panel. La pasarela lo trata como un modelo más, sin respaldos de Groq, porque la
clave es de otra dirección. No lo he probado.

Con cuotas de pago y muchas más peticiones, LiteLLM con Redis sería la opción razonable:
aquí el libro en PostgreSQL basta porque son unos cientos de filas al día.

## Lo que falta

- **Un segundo proveedor.** Los modelos de la ruta son todos de Groq: el respaldo cubre la
  cuota y que falle un modelo, no que se caiga Groq entero. Cloudflare Workers AI tiene un
  plan gratuito con `gpt-oss-20b`; hace falta una cuenta, una clave y medirlo.
- **Un respaldo para el agente.** Falta medir `gpt-oss-120b` con él.
- **Limpiar filas viejas** de `ModelCall`. Con las cuotas de ahora son como mucho unas
  decenas de miles al año.
