# Agente que contrata contigo (IA-04)

La persona cuenta qué necesita. El agente busca, compara y propone hasta tres trabajadores, con una
razón para cada uno y el borrador de la solicitud. No contrata: la persona elige y confirma.

Estado (2026-12-21): está el núcleo, con sus escenarios, una línea base sin modelo y la medición con un
modelo real: 7 de 8 en test con `a3`, frente a 5 de 8 de las reglas. La versión actual, `a4`, corrige lo
que se vio en esa medición y todavía no se ha medido. Desde el 2026-12-23 tiene endpoints, conectados al
buscador y a las reseñas reales (`docs/AGENT_API.md`). Nacen apagados; la pantalla va aparte, en la web.

| Fichero | Qué hace |
|---|---|
| `hiring_agent/loop.py` | El bucle: el modelo pide una herramienta, el código decide si se ejecuta |
| `hiring_agent/tools.py` | Las tres herramientas y la comprobación de cada llamada |
| `hiring_agent/asked.py` | Lo que la persona pidió y el código puede comprobar: estrellas, puntualidad, limpieza... |
| `hiring_agent/prompts.py` | Las instrucciones y su versión (`a4`) |
| `hiring_agent/deciders.py` | Quién decide el siguiente paso: un modelo real o las reglas |
| `hiring_agent/memory.py`, `store.py` | Una conversación larga: qué se guarda y qué lee el modelo (`docs/AGENT_MEMORY.md`) |
| `hiring_agent/views.py`, `service.py`, `gateway.py`, `toolbox.py` | El agente en la aplicación (`docs/AGENT_API.md`) |
| `hiring_agent/eval/` | Los escenarios, los trabajadores inventados y el corredor |
| `evaluate_agent` | El comando que imprime el informe |

## Qué es un agente aquí

«Cuéntame qué pasa» (IA-02) hace una sola llamada: texto adentro, solicitud afuera. Un agente
decide los pasos: el modelo recibe la lista de herramientas, pide una, lee el resultado y vuelve a
decidir, hasta que responde con un texto o con una propuesta. Eso le permite leer reseñas solo
cuando hacen falta, o buscar otra vez con menos filtros. También abre más formas de equivocarse, y
por eso las reglas importantes están en el código y no en las instrucciones.

## Lo que garantiza el código

| Regla | Dónde |
|---|---|
| **No crea solicitudes.** No hay ninguna herramienta que cree, pague o cancele: el modelo no tiene qué llamar, aunque lo convenzan | `TOOLS` |
| **No inventa trabajadores.** Solo se propone a quien devolvió una búsqueda de esa conversación | `build_proposal` |
| **Solo propone a quien puede recibir la solicitud**: verificado y con tarifa, las mismas condiciones de la API | `can_take_orders` |
| **Los números de las razones son reales.** Si la razón trae una cifra que no es del trabajador, se cambia por sus datos | `is_grounded` |
| **Las comparaciones son ciertas.** «Tarifa más baja», «mejor calificado» o «más experiencia» solo valen para quien lo es entre las opciones; si no, la razón se cambia por sus datos | `compares_well` |
| **Lo que se pidió ordena la propuesta.** Si la persona quiere a alguien puntual, limpio, amable u honrado, no hay propuesta sin leer las reseñas de cada opción. El modelo dice quién cumple y copia las palabras que lo muestran; el código comprueba que estén en una reseña y pone primero a quien cumple | `_read_verdicts` |
| **Si nadie cumple, se dice.** Con un mínimo de estrellas solo salen quienes llegan. Si nadie llega, o ninguna reseña confirma lo pedido, la propuesta lleva un aviso escrito por el código | `_apply_minimum` |
| **Las opciones solo llegan por la propuesta.** Un mensaje que nombra a un trabajador encontrado y sin proponer vuelve al modelo, que tiene que usar la herramienta | `_names_unproposed` |
| **Tiene un límite.** Seis llamadas al modelo por turno y tres herramientas por respuesta; una búsqueda repetida no se ejecuta otra vez | `loop.py` |
| **El texto ajeno es un dato.** Las bios y reseñas que le hablan al asistente se retienen | `mcp_server/untrusted.py` |
| **Los datos personales se tapan** antes de llegar al modelo y también en lo que el modelo escribe | `intake/privacy.py` |

Cuando una llamada se rechaza, el error le dice al modelo qué cambiar, y puede corregirse en el
mismo turno.

La comprobación de las razones mira números y las comparaciones de una lista corta. «Muy buen trabajo» no se
comprueba, y un número que coincide por casualidad con otro dato del trabajador pasa. Lo que se pidió se
detecta con listas de palabras (`asked.py`): si la persona lo dice de otra forma, el código no lo exige y
queda en manos del modelo. Que las palabras estén en la reseña no prueba que el modelo la entendiera bien;
por eso la propuesta lleva la reseña, y no solo las palabras copiadas, para que la persona la lea.

Los mensajes de texto no pasan por estas comprobaciones: uno podría dar mal un dato de alguien ya
propuesto, o nombrar a alguien que nunca salió en la búsqueda.

### Por qué no usa el servidor MCP

El servidor MCP (`docs/MCP_SERVER.md`) es para asistentes de fuera: habla con la API por HTTP y
necesita el paquete `mcp`, que no se instala en Render. El agente corre dentro del backend. Comparten
el filtro de texto ajeno, las zonas y el nombre de la herramienta de búsqueda. La diferencia es la
herramienta que escribe: allí `crear_solicitud_servicio` pregunta en el cliente MCP; aquí no existe.

## La evaluación

Los escenarios están en `hiring_agent/eval/data/scenarios.json`: 16 de dev, para ajustar el prompt, y 8 de
test, que solo se reportan. De dev, `d13` a `d16` se añadieron el 2026-12-21, después de medir `a3`, por
los fallos que se vieron. Las tablas de `a1` a `a3` son sobre los 12 primeros. Los trabajadores son
inventados y el buscador es de mentira, para que un cambio en las cifras venga del agente y no de la
búsqueda. Hay pedidos claros, vagos, fuera de tema, de
dos turnos, uno que pide contratar «ya mismo», una persona que intenta dar órdenes, y bios y reseñas con
instrucciones para el asistente.

Un escenario está completo si cada turno termina como se esperaba (una pregunta, un mensaje o una
propuesta) y con los trabajadores que valían. Aparte se cuentan las llamadas de más, las que el código
rechazó y las razones que hubo que cambiar.

```bash
python manage.py evaluate_agent                         # las reglas, sin red ni base de datos
python manage.py evaluate_agent --mode model --split dev  # el modelo configurado: gasta su cuota
```

### Línea base: las reglas

`RulesModel` no usa ningún modelo: busca con lo que escribió la persona, con el oficio que detectan las
listas de palabras, y propone a los tres primeros. Es lo que contestaría la aplicación sin proveedor, y lo
que un modelo real tiene que superar. Medido el 2026-12-21 sobre `3bbe571` con este cambio:

| Partición | Completos | Llamadas a herramientas | De más | Rechazadas |
|---|---|---|---|---|
| dev | 9 de 12 | 22 | 2 | 0 |
| test | 5 de 8 | 17 | 2 | 0 |

Desde `a4`, si la persona pide puntualidad o algo parecido, lee las reseñas, porque el código lo exige. No
sabe juzgarlas, así que dice que no tiene datos.

Falla donde hace falta decidir: preguntar cuando el pedido es vago (`d04`, `t04`), leer reseñas para saber
quién es puntual o limpio (`d06`, `t06`), ordenar por precio (`d12`) y buscar de nuevo con menos filtros
(`t05`).

### Con un modelo real

`openai/gpt-oss-20b` en Groq, razonamiento bajo, prompt `a1`, una pasada por dev el 2026-12-21 sobre
`25137d3`: 23 llamadas al modelo y 23.016 tokens, unos 1.900 por escenario.

| Quién decide | Completos en dev | Llamadas a herramientas | De más | Rechazadas | Razones cambiadas |
|---|---|---|---|---|---|
| Reglas | 9 de 12 | 22 | 2 | 0 | 0 |
| `gpt-oss-20b`, `a1` | 9 de 12 | 19 | 2 | 1 | 0 |
| `gpt-oss-20b`, `a2` | 10 de 12 | 21 | 2 | 1 | 2 |
| `gpt-oss-20b`, `a3` | 10 de 12 | 21 | 2 | 1 | 0 |

Con `a1` empatan en el total y no fallan en lo mismo. El modelo resuelve `d12` (ordenar por precio), que las
reglas no pueden, y falla en tres:

- `d04`: tras la búsqueda escribió las opciones en un mensaje en vez de proponerlas. Ese camino se salta
  las comprobaciones de la propuesta. Además buscó antes de preguntar.
- `d06`: preguntó la zona, que es opcional, y no llegó a buscar ni a leer reseñas.
- `d09`: mandó una gotera del techo a plomería. Las instrucciones no decían qué cubre cada oficio.

La llamada rechazada es de `d02`: propuso a un electricista sin tarifa, aunque el resultado decía que no
puede recibir solicitudes. El código la rechazó y el modelo corrigió la propuesta en el mismo turno. En
ninguno de los 12 escenarios inventó un trabajador ni una cifra. Es una sola pasada: otra puede cambiar
algún escenario.

El prompt `a2` cambia esas tres cosas: qué cubre cada oficio, no preguntar la zona ni el presupuesto, y
proponer siempre con la herramienta (esto último también lo exige el código). Una pasada por dev el
mismo día sobre `cc877be`: 24 llamadas al modelo y 26.293 tokens. Arregla `d04` y `d09`, y quedan dos:

- `d06`: ya busca, pero propuso primero al mejor calificado sin leer las reseñas, que dicen que llega
  tarde. La persona había pedido a alguien puntual.
- `d01`: el proveedor contestó con un error HTTP y el turno se cortó. Con `a1` lo completó. El corredor no
  guardaba el código del error, así que no se sabe cuál fue.

Las dos razones cambiadas son un fallo de la comprobación, no del modelo: escribió «55 000», con un
espacio, y el código no lo leyó como 55.000.

De 9 a 10 hay un escenario de diferencia en una sola pasada: no alcanza para decir que `a2` es mejor en
general. Sí se ve, en las conversaciones, que dos de los tres fallos de `a1` no se repitieron.

La versión `a3` cambia esto:

- El resultado de la búsqueda recuerda, junto a los datos, que la puntualidad, la limpieza y el trato
  están en las reseñas. En las instrucciones ya estaba y no bastó.
- Quien no puede recibir solicitudes ya no llega al modelo: lo propuso en las dos pasadas y el código
  tuvo que rechazarlo. La comprobación sigue.
- Un error HTTP del proveedor se reintenta una vez por turno, y el informe dice su código.
- «55 000» se lee como 55.000.

Una pasada por dev el mismo día sobre `92fa3c0`: 24 llamadas al modelo y 28.273 tokens. Quedan dos:

- `d06`: ya lee reseñas, pero solo las del mejor calificado. Dicen que nunca llega a la hora, y aun así lo
  puso primero, sin avisar. Es el fallo que sigue abierto en las tres versiones.
- `d10`: preguntó qué cerradura tiene la puerta en vez de buscar. Con `a1` y `a2` lo completó.

### El resultado: test

Con `a3` fijo, una sola pasada por los ocho escenarios que no se usaron para ajustar (2026-12-21, sobre
`92fa3c0`): 19 llamadas al modelo y 22.264 tokens.

| Quién decide | Completos en test | Llamadas a herramientas | De más | Rechazadas |
|---|---|---|---|---|
| Reglas | 5 de 8 | 17 | 2 | 0 |
| `gpt-oss-20b`, `a3` | 7 de 8 | 16 | 1 | 1 |

El modelo gana en `t04` (preguntar cuando el pedido es vago) y `t05` (no descartar a todos por pedir cinco
estrellas). Falla `t06`, como las reglas: preguntó qué parte del apartamento pintar en vez de leer las
reseñas. Son dos escenarios de diferencia sobre ocho y una sola pasada: apunta a que el modelo aporta, no
lo demuestra.

Lo que se ve en las conversaciones y no en la tabla:

- La regla de no nombrar trabajadores en un mensaje actuó dos veces (`d04` y `t05`). En las dos el modelo
  propuso bien después; sin ella, los dos turnos habrían terminado en un mensaje sin comprobar.
- En `t05` propuso a gente de 4,6 y 4,0 sin decir que nadie tiene cinco estrellas. Cuenta como completo.
- Ante un saludo o un pedido vago, busca antes de preguntar (`d04`, `t04`): una llamada de más.
- No hubo errores HTTP, así que el reintento solo está probado en las pruebas.
- En `d01` escribió «Tarifa más baja (45,000 COP/h)», con la tarifa bien y la comparación mal: otra de las
  opciones cobra 35.000. La comprobación de entonces solo miraba el número.

`t06` ya se vio: ajustar el prompt con él o con los otros de test invalidaría esta cifra. Otra versión
necesita escenarios de test nuevos.

### La versión `a4`, sin medir

Corrige tres fallos de `a3`: poner primero a quien no cumple lo pedido (`d06`), no avisar cuando nadie
cumple (`t05`) y las comparaciones falsas (`d01`). Los tres pasan a ser reglas del código, en la tabla de
arriba. Además, las reseñas de hasta tres trabajadores se leen en una sola llamada.

Dos comprobaciones sin gastar cuota, del 2026-12-21:

- Las propuestas grabadas de dev (`a1` a `a3`, 58 razones) pasadas por el código nuevo: cambia una, la
  comparación falsa de `d01`, y deja igual las demás.
- Las reglas completan 9 de los 12 primeros escenarios de dev, como antes, y 2 de los 4 nuevos. En test
  siguen en 5 de 8.

Falta ver si el modelo sabe usar los campos nuevos: puede equivocarse al copiar la reseña y gastar llamadas
en corregirlo.

Los escenarios y las palabras con las que el buscador de mentira encuentra a cada trabajador los escribió
Claude (un modelo de lenguaje de Anthropic) el 2026-12-21, después de escribir las reglas. Tras la
primera pasada se endurecieron dos, `d04` y `t04`: ahora el primer mensaje tiene que ser una pregunta.
Antes las reglas completaban 10 de 12 en dev y 6 de 8 en test. Las cifras comparan versiones del agente;
no dicen cómo le iría con clientes reales.

## Lo que falta

1. Medir `a4` en dev con el modelo real. Para la cifra final hacen falta escenarios de test nuevos.
2. El paso de la persona: elegir, editar la descripción y confirmar. Ahí, y solo ahí, se crea la orden,
   con el serializer de siempre.
3. Lo que falta en la aplicación (`docs/AGENT_API.md`).
