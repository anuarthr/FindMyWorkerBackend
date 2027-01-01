# Trazas de la IA (IA-15)

Los paneles dicen cuántas veces falla la IA. Una traza dice qué pasó en una respuesta
concreta: a qué modelo se le preguntó, qué herramientas usó, qué le rechazó el código,
cuánto tardó cada paso y cuántos tokens gastó. Sirve para contestar «¿por qué esta vez
contestaron las reglas?» o «¿en qué se fueron esos cuatro segundos?» sin reproducir nada.

Usa OpenTelemetry, el estándar abierto de las trazas, con sus nombres para la IA
generativa. Se guardan en la base de la app durante 14 días y las ven los administradores.

```
root('agent', 'invoke_agent hiring_agent')          una respuesta     ai_traces/spans.py
  span('wait_for_room')                             cada paso
  span('gateway agent')
    span('chat openai/gpt-oss-20b', kind=CLIENT)
  span('execute_tool buscar_trabajadores')
      |
      v
Recorder: solo los nombres de la lista, una fila     ai_traces/recorder.py, attributes.py
      |
      v
GET /api/admin/ai-traces/<id>/: los pasos y lo que destaca     ai_traces/findings.py
```

| Fichero | Qué hace |
|---|---|
| `ai_traces/attributes.py` | la lista de lo que puede guardar una traza: el nombre y la clase de valor de cada dato |
| `ai_traces/spans.py` | `root()` abre la traza de una respuesta y `span()`, cada paso |
| `ai_traces/recorder.py` | junta los pasos y guarda la fila cuando termina la respuesta |
| `ai_traces/findings.py` | lo que destaca en una traza, en códigos |
| `ai_gateway/tracing.py` | lo que deja cada llamada a un modelo |
| `hiring_agent/tracing.py` | lo que deja cada turno del agente y cada herramienta |
| `intake/views.py`, `knowledge/answers.py`, `agreements/answers.py` | lo que dejan las otras funciones |
| `hiring_agent/eval/traced.py` | la comprobación de que la traza explica los fallos |

## Qué se guarda y qué no

Nunca un texto: ni lo que escribió la persona, ni lo que contestó el modelo, ni las
instrucciones, ni los textos que recibió una herramienta, ni el mensaje de un error. Tampoco
de quién era la respuesta. El estándar también pide dejar fuera por defecto las
instrucciones, los mensajes y las respuestas del modelo.

`attributes.py` tiene la lista de nombres y la clase de valor de cada uno (un código sin
espacios de hasta 80 caracteres, un número, un sí o no, o una lista corta de ellos), y lo
demás se descarta antes de guardar. Una frase no cabe en ninguno, pero un nombre o un teléfono
sí cabría en un código: por eso los códigos son siempre palabras nuestras y nunca algo que
escribió la persona o el modelo. De los números de trabajador solo quedan los que salieron de
una búsqueda, porque el modelo puede tomar por uno la cédula que alguien escribió.

Lo que sí queda es lo que hace falta para entender un fallo: el modelo, los tokens, el motivo
del error, el oficio y la zona que buscó el agente, los números de los trabajadores que
encontró y propuso, por qué el código le devolvió una propuesta, qué pasajes encontró y citó
la ayuda, y si quien la revisa dio cada frase por buena (`yes`, `partly` o `no`). Del chat de una orden, cuántos mensajes se leyeron y sobre qué temas hubo acuerdo
(`price`, `date`...), sin el precio, el día ni la hora.

**No es anónimo para quien tenga acceso a la base.** El número de la conversación está en la
traza y lleva a la cuenta. Borrar la conversación no borra la traza, que se queda hasta
cumplir sus 14 días, y la cuenta todavía se puede encontrar por la hora en `AgentTurnLog` o en
`IntakeLog`. La API y su página no lo enseñan.

| Nombres | De quién son |
|---|---|
| `gen_ai.*`, `http.*`, `error.type` | de OpenTelemetry. Los de IA generativa salen de [open-telemetry/semantic-conventions-genai](https://github.com/open-telemetry/semantic-conventions-genai) (commit `984cd33`, leído el 2026-12-24) y están «en desarrollo»: pueden cambiar, y por eso solo se escriben en `attributes.py` |
| `findmyworker.*` | nuestros, para lo que el estándar no nombra: quién contestó, por qué no lo hizo el modelo, el estado de cada modelo, lo que hizo el código con cada herramienta |

Para el resultado de una evaluación, el estándar tiene un evento, `gen_ai.evaluation.result`, uno por
resultado (en desarrollo, commit `753c589`, leído el 2026-12-30). Aquí solo se guardan pasos y no
eventos: lo que dice la revisión de cada frase va junto en su paso, en `findmyworker.knowledge.verdicts`.

## Dónde hay trazas

| Función | Raíz | Pasos |
|---|---|---|
| «Cuéntame qué pasa» (`POST /api/intake/`) | `invoke_workflow problem_intake` | la pasarela y cada intento con un modelo |
| El agente (`POST /api/agent/conversations/<id>/messages/`) | `invoke_agent hiring_agent` | la espera por la cuota del minuto, la pasarela, cada intento, cada herramienta, y las reglas cuando terminan ellas |
| La ayuda con respuesta redactada (`POST /api/knowledge/answer/`) | `invoke_workflow knowledge_answer` | la búsqueda de los pasajes (`retrieval`), la espera, la pasarela y cada intento. Si escribió algo, la revisión (`review`) con los suyos |
| «¿Qué acordamos?» (`POST /api/orders/<id>/agreements/`) | `invoke_workflow chat_agreements` | la espera, la pasarela y cada intento; sin pasos si leyeron las reglas sin preguntar a nadie |

La distinción es del estándar: `invoke_agent` cuando el modelo decide los pasos con sus
herramientas, `invoke_workflow` cuando los decide el código.

La búsqueda sola (`POST /api/knowledge/`) no pregunta a ningún modelo y no deja traza. Tampoco
lo que se rechaza antes de empezar: un texto demasiado corto, una conversación ajena, un
mensaje mientras se contesta otro.

Las evaluaciones no guardan ninguna. `span()` no escribe nada si nadie abrió una traza con
`root()`, y la del agente, que sí las abre, las recoge con `keep()` en vez de guardarlas.

## Cómo se lee

Un turno en el que alguien pidió un trabajador puntual (con un modelo simulado, 2026-12-24):

```
     0 ms  invoke_agent hiring_agent             4.007 ms   propuso a tres personas
     1 ms    wait_for_room                       2.996 ms   la cuota del minuto estaba llena
 2.998 ms    gateway agent                         502 ms
 2.999 ms      chat openai/gpt-oss-20b             500 ms   2.350 tokens leídos
 3.500 ms    execute_tool proponer_opciones          2 ms   devuelta: second_look
 3.503 ms    gateway agent                         502 ms
 3.504 ms      chat openai/gpt-oss-20b             500 ms   2.350 tokens leídos
 4.005 ms    execute_tool proponer_opciones          2 ms   aceptada
```

Tres de los cuatro segundos fueron la espera, y el código le devolvió la primera propuesta
para que leyera otra vez las reseñas. Eso mismo dice `findings`:
`[{"code": "waited", "ms": 2996.0}, {"code": "second_look", "tool": "proponer_opciones"}]`.

| Código | Qué pasó | Datos |
|---|---|---|
| `model_failed` | un modelo no dio una respuesta que sirviera; si después contestó otro, está en los pasos siguientes | `model`, `reason` |
| `nobody_asked` | no se pudo preguntar a ningún modelo | `reason`, `states` (el estado de cada uno, como en `docs/AI_GATEWAY.md`) |
| `waited` | esperó a que volviera la cuota del minuto | `ms` |
| `refused` | el código no aceptó lo que pidió o escribió el modelo | `tool`, `reason` |
| `second_look` | le devolvió una propuesta para que mirara otra vez las reseñas | `tool` |
| `nothing_found` | una búsqueda sin resultados | `tool` |
| `rules` | contestaron las reglas | `reason` |
| `not_written` | la ayuda no redactó una respuesta; la persona vio los pasajes, si alcanzaban | `reason` |
| `reasons_replaced` | razones que escribió el modelo y no salían de los datos | `count` |
| `left_out` | algo que se leyó en un chat y sus mensajes no prueban: no se enseñó, y la persona vio en qué mensajes mirar | `reason` |
| `lowered` | acuerdos de un chat que solo había escrito una de las dos personas: salieron como propuestas | `count` |
| `stopped` | el agente terminó sin respuesta | `reason` |
| `broke` | una excepción | `reason` (su clase) y `step` (dónde) |

`tool` es el nombre de la herramienta, o `unknown` si el modelo se inventó una. Con lo que no es
una herramienta es el nombre del paso: `check_message` si lo rechazado fue un mensaje,
`retrieval` si la ayuda no encontró pasajes. Los motivos de `refused` están en
`hiring_agent/tools.py` y `loop.py`:

| Motivo | Qué hizo el modelo |
|---|---|
| `unknown_tool`, `bad_arguments`, `too_many_calls` | llamó mal a una herramienta |
| `worker_not_found`, `cannot_take_orders` | propuso a alguien, o pidió sus reseñas, sin que saliera en una búsqueda; o propuso a quien no puede recibir solicitudes |
| `better_rated_left_out` | dejó fuera a quien sí llega a la calificación pedida |
| `reviews_not_read`, `verdict_missing`, `quote_not_in_reviews` | opinó de la puntualidad, la limpieza, el trato o la honradez sin leer las reseñas, sin decir si cumplen o con palabras que no están en ellas |
| `names_unproposed_workers` | nombró trabajadores en un mensaje en vez de proponerlos |

El motivo de `model_failed` y de `not_written` es el de la pasarela (`docs/AI_GATEWAY.md`) o, si la
ayuda descartó lo que escribió el modelo, la comprobación que no pasó (`knowledge/writing.py`). En
el registro de la pasarela ese intento sigue siendo `invalid_output`.

| Motivo | Qué escribió el modelo |
|---|---|
| `citation_missing`, `unknown_passage` | una frase que no cita ningún pasaje, o que cita uno que no recibió |
| `figures_not_in_passages` | una cifra, un plazo o un artículo que no está en los pasajes que cita |
| `has_link` | un enlace |
| `not_backed` | una frase que quien la revisa no encontró entera en el pasaje que cita |
| `review_incomplete` | una revisión que no dice algo de cada frase (`knowledge/review.py`) |
| `invalid_output` | una respuesta con otra forma |

El motivo de `left_out` es la comprobación que no pasó (`agreements/reading.py`):

| Motivo | Qué dijo quien leyó el chat |
|---|---|
| `citation_missing`, `unknown_message` | un dato que no cita ningún mensaje, o que cita uno que no está |
| `value_not_in_messages` | una cifra, un día o una hora que no están en los mensajes que cita |
| `unit_not_in_messages` | un precio por hora, por día, por metro o por unidad que sus mensajes no dicen |

## La API

Solo para administradores (`is_staff`), solo lectura, 60 peticiones por minuto.

`GET /api/admin/ai-traces/?feature=agent&source=rules&outcome=proposal&page=2`: las últimas
respuestas, de diez en diez. Los filtros son opcionales.

```json
{
  "count": 12, "next": "...", "previous": null,
  "results": [{
    "id": "3f1c0e0c5d5b4a3c9f1d2b7a6e8f9012", "started_at": "2026-12-24T11:40:12.345678-05:00",
    "duration_ms": 4006.6, "feature": "agent", "source": "model", "outcome": "proposal", "reason": "",
    "model_calls": 2, "input_tokens": 4700, "output_tokens": 480
  }]
}
```

| Campo | Valores |
|---|---|
| `feature` | `intake`, `agent`, `knowledge` o `agreements` |
| `source` | quién contestó: `model`, `cache` (una respuesta del modelo ya guardada), `rules`, `guard` (solo había órdenes para el asistente) o `search` (la ayuda no preguntó a nadie, o la respuesta no sirvió, y solo hay lo que dio la búsqueda). Vacío si se rompió antes |
| `outcome` | `request` u `out_of_scope` («Cuéntame qué pasa»); `proposal`, `message` o `stopped` (el agente); `written`, `not_in_sources` o `unavailable` (la ayuda); `agreed`, `proposed` o `nothing` (lo más que encontró en el chat); `error` si salió una excepción |
| `reason` | por qué no contestó el modelo, o la clase de la excepción |

`GET /api/admin/ai-traces/<id>/`: lo mismo, más `findings` y `spans`, los pasos en el orden
en que empezaron. El primero es la respuesta entera.

```json
{"id": "9a1b2c3d4e5f6071", "parent": "0f1e2d3c4b5a6978", "name": "execute_tool buscar_trabajadores",
 "kind": "internal", "start_ms": 3315.8, "duration_ms": 9.3,
 "attributes": {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "buscar_trabajadores",
                "gen_ai.tool.type": "function", "findmyworker.tool.outcome": "ok",
                "findmyworker.trade": "PLUMBER", "findmyworker.zone": "gaira", "findmyworker.workers": [1, 3, 2]}}
```

`findmyworker.gateway.request_id` es el `request_id` de las filas de `ModelCall`, la tabla de
la pasarela: con él se llega a ellas en la base. El panel de la pasarela no lo enseña.

## ¿Explica los fallos?

Es la prueba de que lo guardado alcanza. La evaluación del agente (`docs/HIRING_AGENT.md`)
sabe por qué falla cada escenario porque tiene el turno entero. `eval/traced.py` arma otra vez
el turno solo con su traza, sin ningún texto, y busca los fallos otra vez. Tienen que salir los
mismos: cuenta como diferencia uno que falte y también uno que sobre.

| De quién son las decisiones | Escenarios | Fallos | Los mismos solo con la traza |
|---|---|---|---|
| las reglas (`python manage.py evaluate_agent`) | 24 | 5 | 5 |
| el modelo real, grabadas al medir de la a1 a la a6 y repetidas con el código de hoy | 92 | 19 | 19 |

Medido el 2026-12-24. Las grabaciones están en el equipo donde se midió y no en el
repositorio; las reglas se pueden repetir, y el informe de `evaluate_agent` termina con esa
cuenta. `hiring_agent/tests/test_tracing.py` lo comprueba con un turno por cada clase de fallo
que hoy sabe nombrar la evaluación. Una clase nueva necesita ahí el suyo.

Lo que una traza no dice es por qué el modelo eligió un paso: dice cuál fue, con qué datos y
qué pasó después.

## Cuánto ocupa y qué cuesta

- Una fila por respuesta. En quince ejemplos del 2026-12-24, los pasos ocupan de 0,6 a 7,3 KB
  de JSON (2,3 de media). El turno más largo del agente, con seis llamadas al modelo y tres
  herramientas en cada una, son 15 KB.
- Dos topes frenan un día raro: 100 pasos por respuesta (`recorder.MAX_SPANS`, 38 KB) y 500
  respuestas al día (`recorder.MAX_PER_DAY`), que a 2,3 KB son 16 MB en dos semanas. El
  segundo es de cada proceso y empieza de cero cuando el servidor arranca, así que no pone un
  máximo a la base.
- 14 días (`models.RETENTION`). Las borra el arranque, con `python manage.py purge_ai_traces`, así
  que un servidor que no se reinicia las tiene más tiempo.
- Cada respuesta escribe una fila más, cuando ya está hecha. Si eso falla, queda en el registro
  y la persona recibe su respuesta igual.
- `AI_TRACES=False` deja de guardar trazas nuevas. Las que hay se pueden leer hasta que el
  arranque las borre. Viene encendido.

## Decisiones

- **En la base de la app y no en un recolector.** Lo habitual es mandar las trazas a un
  proceso aparte (Jaeger, Grafana Tempo), que habría que alojar también. Aquí el último paso
  de OpenTelemetry es una clase nuestra que guarda una fila.
- **OpenTelemetry aunque se guarde aquí.** El código que mide no sabe dónde acaban los datos.
  Mandarlos además a Langfuse o a otra herramienta sería añadir su exportador en
  `spans.tracer()`, sin tocar la pasarela ni el agente. Antes habría que pasarle la lista de
  `attributes.py`: quien descarta lo que no está en ella es el `Recorder`, y un exportador
  puesto a su lado lo recibiría todo.
- **Langfuse, todavía no.** Haría falta una cuenta, y los datos saldrían a otra empresa. Es una
  decisión del dueño de la app, no del código.
- **Todas las respuestas y no una muestra.** Con el tráfico de la demo caben, y la que interesa
  suele ser la rara.
- **Los pasos en un JSON y no en una tabla.** Se escriben una vez y se leen siempre juntos.

## Añadir una función

1. Abre la traza donde empieza la respuesta, con un nombre de hasta 20 letras para `feature`:
   `with root('precios', 'invoke_workflow price_estimate') as trace:`.
2. Al terminar, `trace.set_attributes({SOURCE: ..., OUTCOME: ...})`. Si usa la pasarela, sus
   intentos ya quedan dentro.
3. Si necesita un dato nuevo, su nombre va en `attributes.py` con su clase de valor. Lo que no
   está en esa lista no se guarda.
4. El nombre de un paso y cada código tienen que ser palabras nuestras. Los nombres de los pasos
   no pasan por la lista, y una palabra que escribió la persona sí cabe en un código.
5. Añade el caso a `ai_traces/tests/test_features.py`, que comprueba que nada de lo escrito
   acaba en una traza.
