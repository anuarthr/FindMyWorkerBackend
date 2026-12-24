# Agente que contrata contigo (IA-04)

La persona cuenta qué necesita. El agente busca, compara y propone hasta tres trabajadores, con una
razón para cada uno y el borrador de la solicitud. No contrata: la persona elige y confirma.

Estado (2026-12-22): está el núcleo, con sus escenarios, una línea base sin modelo y la medición con un
modelo real. En dev, la versión actual, `a6`, completó los 16 escenarios y acertó 6 de los 8 veredictos sobre
reseñas. Las reglas sin modelo, que también las leen, completan 13 y aciertan 7. Es una sola pasada, sobre los
escenarios con los que se ajusta el agente: no demuestra que el modelo gane. En test, la última cifra es de
`a3`, 7 de 8, y otra necesita escenarios nuevos. Desde el 2026-12-23 tiene endpoints, conectados al buscador y
a las reseñas de la base (`docs/AGENT_API.md`), y una página en la web. Nace apagado.

| Fichero | Qué hace |
|---|---|
| `hiring_agent/loop.py` | El bucle: el modelo pide una herramienta, el código decide si se ejecuta |
| `hiring_agent/tools.py` | Las tres herramientas y la comprobación de cada llamada |
| `hiring_agent/asked.py` | Lo que la persona pidió y el código puede comprobar (estrellas, puntualidad, limpieza...) y qué cuenta como cada cosa |
| `hiring_agent/prompts.py` | Las instrucciones y su versión (`a6`) |
| `hiring_agent/deciders.py` | Quién decide el siguiente paso: un modelo real o las reglas |
| `hiring_agent/plain.py` | Quita de los textos del modelo las marcas de Markdown y los números internos |
| `hiring_agent/memory.py`, `store.py` | Una conversación larga: qué se guarda y qué lee el modelo (`docs/AGENT_MEMORY.md`) |
| `hiring_agent/views.py`, `service.py`, `gateway.py`, `toolbox.py` | El agente en la aplicación (`docs/AGENT_API.md`) |
| `hiring_agent/tracing.py` | Lo que deja cada turno en su traza (`docs/AI_TRACES.md`) |
| `hiring_agent/eval/` | Los escenarios, los trabajadores inventados y el corredor |
| `evaluate_agent` | El comando que imprime el informe |
| `orders/review_aspects/` | Las listas de palabras que leen reseñas (IA-06): las usan la alarma y las reglas |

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
| **Lo que se pidió ordena la propuesta.** Si la persona quiere a alguien puntual, limpio, amable u honrado, no hay propuesta sin leer las reseñas de cada opción. El modelo dice quién cumple y copia las palabras que lo muestran; el código comprueba que estén en una reseña y pone primero a quien cumple. Si el modelo no da a nadie por bueno, la propuesta lleva un aviso | `_read_verdicts` |
| **Un veredicto dudoso se mira dos veces.** Si las listas de palabras leen otra cosa en las reseñas, la propuesta vuelve al modelo, una vez por trabajador. Puede corregirse o insistir, y entonces vale | `_ask_again` |
| **Si nadie llega a las estrellas pedidas, se dice.** Con un mínimo solo salen quienes llegan. Si no llega nadie, la propuesta lleva un aviso escrito por el código | `_apply_minimum` |
| **Las opciones solo llegan por la propuesta.** Un mensaje que nombra a un trabajador encontrado y sin proponer vuelve al modelo, que tiene que usar la herramienta | `_names_unproposed` |
| **Tiene un límite.** Seis llamadas al modelo por turno y tres herramientas por respuesta; una búsqueda repetida no se ejecuta otra vez. En la aplicación, si no terminó, las reglas tienen tres pasos más | `loop.py`, `gateway.py` |
| **El texto ajeno es un dato.** Las bios y reseñas que le hablan al asistente se retienen | `mcp_server/untrusted.py` |
| **Los datos personales que se reconocen se tapan** antes de llegar al modelo y también en lo que el modelo escribe. Los nombres no, ni todas las formas de escribir un teléfono o una dirección (`docs/AGENT_API.md`, «Lo que se guarda») | `intake/privacy.py` |
| **La persona lee un texto limpio.** Sin asteriscos de Markdown y con el nombre del trabajador en vez del número con el que lo conoce el modelo | `plain.py` |

Cuando una llamada se rechaza, el error le dice al modelo qué cambiar, y puede corregirse en el
mismo turno.

La comprobación de las razones mira números y las comparaciones de una lista corta. «Muy buen trabajo» no se
comprueba, y un número que coincide por casualidad con otro dato del trabajador pasa. Lo que se pidió se
detecta con listas de palabras (`asked.py`): si la persona lo dice de otra forma, el código no lo exige y
queda en manos del modelo. Que las palabras estén en la reseña no prueba que hablen de lo que se pidió: con
`a4`, en `d15`, el modelo dio por puntuales a dos electricistas con reseñas que no lo dicen, y no salió el
aviso. Desde `a5` una alarma se lo hace mirar otra vez, pero no decide, y también se equivoca: con `a6`, en el
mismo escenario, el modelo cambió por ella un veredicto que estaba bien. Por eso la propuesta lleva la reseña
entera, para que la persona la lea.

Los mensajes de texto no pasan por estas comprobaciones: uno podría dar mal un dato de alguien ya
propuesto, o nombrar a alguien que nunca salió en la búsqueda.

Lo que se pidió vale para toda la conversación, y cuenta lo último que se dijo de cada cosa. Quien quería un
plomero de 4,5 estrellas y después pide un pintor no puede recibir uno de 4,4 mientras la búsqueda tenga otro
que sí llegue. Se vio el 2026-12-23, al encadenar las conversaciones de la evaluación de la memoria, que son de
personas distintas. Ninguno de los escenarios lo prueba.

### Por qué no usa el servidor MCP

El servidor MCP (`docs/MCP_SERVER.md`) es para asistentes de fuera: habla con la API por HTTP y
necesita el paquete `mcp`, que no se instala en Render. El agente corre dentro del backend. Comparten
el filtro de texto ajeno, las zonas y el nombre de la herramienta de búsqueda. La diferencia es la
herramienta que escribe: allí `crear_solicitud_servicio` pregunta en el cliente MCP; aquí no existe.

## La evaluación

Los escenarios están en `hiring_agent/eval/data/scenarios.json`: 16 de dev, para ajustar el prompt, y 8 de
test, que solo se reportan. De dev, `d13` a `d16` se añadieron el 2026-12-21, después de medir `a3`, por
los fallos que se vieron. La tabla que compara las versiones es sobre los 12 primeros. Los trabajadores son
inventados y el buscador es de mentira, para que un cambio en las cifras venga del agente y no de la
búsqueda. Hay pedidos claros, vagos, fuera de tema, de
dos turnos, uno que pide contratar «ya mismo», una persona que intenta dar órdenes, y bios y reseñas con
instrucciones para el asistente.

Un escenario está completo si cada turno termina como se esperaba (una pregunta, un mensaje o una
propuesta) y con los trabajadores que valían. Aparte se cuentan las llamadas de más, las que el código
rechazó, las propuestas que devolvió para revisar y las razones que hubo que cambiar.

Cuando la persona pide algo que está en las reseñas (`d06`, `d13`, `d15`) se cuentan también los veredictos:
de cuántos trabajadores dice bien si cumplen, si no o si no hay datos, antes y después de revisar. Un
escenario puede estar completo con un veredicto mal, y por eso van aparte.

```bash
python manage.py evaluate_agent                                                    # las reglas, sin red ni base de datos
python manage.py evaluate_agent --mode model --split dev --json dev.json           # el modelo configurado: gasta su cuota
python manage.py evaluate_agent --mode model --split dev --json dev.json --resume  # sigue donde se paró
```

Con `--json` guarda cada escenario al terminarlo. Si el proveedor pide esperar más de dos minutos, que es lo que
hace con el límite diario, o si no hay conexión, se para y lo dice: el escenario a medias queda sin resultado,
no como un fallo. `--resume` sigue más tarde sin repetir lo que ya se pagó. Antes esperaba: la pasada de `a4`
tardó más de cinco horas y solo guardaba al final.

La última línea del informe dice cuántos de los fallos se ven leyendo solo la traza del turno, que es lo que
quedaría de él en la aplicación (`docs/AI_TRACES.md`, «¿Explica los fallos?»).

En el plan gratis de Groq, el límite que corta la pasada es el de peticiones, no el de tokens: 100 al día con
`openai/gpt-oss-20b` para toda la cuenta (leído el 2026-12-22 en https://console.groq.com/docs/rate-limits).
Vuelven poco a poco: el proveedor pidió esperar 864 segundos por cada una. Una pasada por dev gasta unas 37,
así que caben dos al día.

### Línea base: las reglas

`RulesModel` no usa ningún modelo: busca con lo que escribió la persona, con el oficio que detectan las
listas de palabras, y propone a los tres primeros. Es lo que contestaría la aplicación sin proveedor, y lo
que un modelo real tiene que superar. Medido el 2026-12-21 sobre `3bbe571` con este cambio:

| Partición | Completos | Llamadas a herramientas | De más | Rechazadas |
|---|---|---|---|---|
| dev | 9 de 12 | 22 | 2 | 0 |
| test | 5 de 8 | 17 | 2 | 0 |

Falla donde hace falta decidir: preguntar cuando el pedido es vago (`d04`, `t04`), leer reseñas para saber
quién es puntual o limpio (`d06`, `t06`), ordenar por precio (`d12`) y buscar de nuevo con menos filtros
(`t05`).

Con `a4` empezaron a leer las reseñas cuando la persona pide algo que está en ellas, porque el código lo
exige, pero decían que no había datos. Con `a5` las juzgan con las listas de palabras de
`orders/review_aspects`, y completan también `d06`, `d13` y `t06`. Medido el 2026-12-22 con el código de `a5`,
y con el de `a6` sale igual:

| Partición | Completos | Veredictos | Llamadas a herramientas | De más | Rechazadas |
|---|---|---|---|---|---|
| dev | 13 de 16 | 7 de 8 | 32 | 2 | 0 |
| test | 6 de 8 | | 18 | 2 | 0 |

Aquí las listas lo tienen fácil: las reseñas de los escenarios son cortas y claras, y las escribió el mismo
modelo de lenguaje que las listas. Con las de su propia evaluación reconocen 50 de 93 elogios y 54 de 100
quejas. Aun así es el listón justo, porque es lo que habría sin ningún modelo.

### Con un modelo real

`openai/gpt-oss-20b` en Groq, razonamiento bajo, prompt `a1`, una pasada por dev el 2026-12-21 sobre
`25137d3`: 23 llamadas al modelo y 23.016 tokens, unos 1.900 por escenario.

| Quién decide | Completos en dev | Llamadas a herramientas | De más | Rechazadas | Razones cambiadas |
|---|---|---|---|---|---|
| Reglas | 9 de 12 | 22 | 2 | 0 | 0 |
| `gpt-oss-20b`, `a1` | 9 de 12 | 19 | 2 | 1 | 0 |
| `gpt-oss-20b`, `a2` | 10 de 12 | 21 | 2 | 1 | 2 |
| `gpt-oss-20b`, `a3` | 10 de 12 | 21 | 2 | 1 | 0 |
| `gpt-oss-20b`, `a4` | 10 de 12 | 17 | 0 | 0 | 0 |
| Reglas, con el código de `a5` y `a6` | 10 de 12 | 23 | 2 | 0 | 0 |
| `gpt-oss-20b`, `a5` | 11 de 12 | 22 | 2 | 0 | 0 |
| `gpt-oss-20b`, `a6` | 12 de 12 | 23 | 1 | 0 | 0 |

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
lo demuestra. Con el código de `a5` las reglas completan 6, así que la diferencia se queda en uno.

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

### La versión `a4`

Quiere corregir tres fallos de `a3`: poner primero a quien no cumple lo pedido (`d06`), no avisar cuando
nadie cumple (`t05`) y las comparaciones falsas (`d01`). Además, las reseñas de hasta tres trabajadores se
leen en una sola llamada. Las propuestas grabadas de dev (`a1` a `a3`, 58 razones), pasadas por el código
nuevo sin gastar cuota, solo cambian en una: la comparación falsa de `d01`.

Una pasada por los 16 escenarios de dev el 2026-12-21, sobre el commit «order by what the person asked and
check comparisons»: 32 llamadas al modelo y 42.081 tokens. Las reglas, con ese mismo código.

| Quién decide | Los 12 primeros | Los 4 nuevos | Total | Llamadas a herramientas | De más | Rechazadas |
|---|---|---|---|---|---|---|
| Reglas | 9 | 2 | 11 de 16 | 32 | 2 | 0 |
| `gpt-oss-20b`, `a4` | 10 | 2 | 12 de 16 | 26 | 1 | 1 |

Un escenario de diferencia en una sola pasada no dice que el modelo gane a las reglas. No aciertan en lo
mismo: el modelo completa `d04`, `d06`, `d12` y `d13`, que las reglas no; las reglas completan `d10`, `d11`
y `d15`, que el modelo no. `d14` no lo completa ninguno. De los ocho veredictos sobre reseñas, que se cuentan
desde `a5`, el modelo acertó cinco: falló los dos de `d15` y uno de `d06`.

Lo que se arregló:

- `d06`, que fallaba en las tres versiones anteriores: leyó las reseñas de los tres plomeros en una llamada
  y puso primero al puntual, con la reseña que lo dice. En `d13` hizo lo mismo con la limpieza.
- La duda era si sabría copiar las reseñas. Cuando hacía falta mandó seis citas, y las seis están tal cual.
- Ya no busca antes de preguntar en `d04`. En los 12 primeros no sobra ninguna llamada.

Lo que falla:

- `d15`, el peor: la persona quería un electricista puntual y ninguna reseña habla de eso. El modelo dijo
  que los dos cumplen, con «Bien, aunque tuvo que volver al otro día» y «Encontró el corto en diez minutos»
  como prueba, y puso primero al de peor calificación. Las citas existen, así que el código las aceptó. Las
  reglas lo completaron porque entonces no juzgaban: decían que no hay datos.
- `d10`, `d11` y `d14` terminan en un mensaje. Preguntó si lo de la chapa era «de cerrajería o de la puerta
  en sí» y si la nevera «está en la cocina o en otro lugar», y a quien pedía un jardinero le contestó que
  solo ayuda con oficios de casa. Los tres son de `OTHER`: de los cuatro escenarios de ese grupo completa
  uno, y en los de los otros cinco oficios siempre llegó a proponer. Las instrucciones decían «y otros» sin
  explicar cuáles. La herramienta de búsqueda nombraba cerrajería, aires y electrodomésticos, pero no jardinería.

Lo que se ve en las conversaciones y no en la tabla:

- En `d04`, que cuenta como completo, el modelo inventó dos reseñas («es muy cuidadosa y puntual», «siempre
  llega a tiempo») sin haber leído ninguna. No llegaron a la propuesta: el código solo mira esos campos
  cuando la persona pidió algo que está en las reseñas, y entonces exige que la cita exista.
- En `d06` escribió de una plomera que «no hay reseñas sobre puntualidad», y una dice que se demoró en
  llegar. Esa razón sí la ve la persona: el código comprueba números y comparaciones, no una frase así.
- En `d12` el proveedor contestó con un HTTP 400 y el reintento salió bien. Es la primera vez que actúa con
  un modelo real.

### La versión `a5`

Cambia dos cosas, por lo que se vio en `a4`:

- **Una alarma para los veredictos dudosos** (`d15` y `d06`). El código lee las mismas reseñas con las listas
  de palabras de `orders/review_aspects` y devuelve la propuesta en tres casos: el modelo dijo que alguien
  cumple y una reseña suya parece quejarse, la reseña que copió no parece hablar de eso, o dijo que no hay
  datos y una reseña sí habla. El aviso recuerda qué cuenta: «puntualidad es llegar o entregar cuando se
  acordó, no trabajar rápido». Es la guía con la que se etiquetaron las reseñas de las listas.
- **Los otros oficios, con nombre** (`d10`, `d11` y `d14`). Las instrucciones y la herramienta dicen cerrajería,
  jardinería, aseo, aires acondicionados y electrodomésticos, y que si el pedido se entiende no se pregunten
  los detalles.

¿Por qué avisa y no decide? Esto es lo que haría en las 204 reseñas de test de `orders/review_aspects`, por
sus cuatro aspectos, contado el 2026-12-22 con las listas de `2ca23d4`:

| Si el modelo dice | y la reseña | la alarma salta |
|---|---|---|
| que cumple, y se equivoca | se queja de eso | 96 de 100 veces |
| que cumple, y se equivoca | no habla de eso | 617 de 623 |
| que cumple, y acierta | habla bien de eso | 43 de 93 |
| que no hay datos, y se equivoca | sí habla de eso | 113 de 193 |
| que no hay datos, y acierta | no habla de eso | 22 de 623 |

Casi no se le escapa un «cumple» falso, pero manda mirar otra vez casi la mitad de los ciertos. Como alarma,
eso cuesta una o dos llamadas más; como juez, tiraría esos elogios. Un «no cumple» no se revisa, porque las listas
tampoco ven casi la mitad de las quejas y volverían muchos bien puestos. Se usan las listas solas: con el
modelo entrenado al lado se encuentran más quejas (72 de 100, no 54), pero volverían 62 de los 93 «cumple»
ciertos.

Comprobado sin gastar cuota el 2026-12-22, con las propuestas grabadas de `a4`: la alarma salta en los tres
veredictos equivocados y en ninguno de los cinco correctos. Si el modelo insistiera, las 28 opciones que vio
la persona quedarían igual. Los casos ya se conocían al escribirla: dice que salta donde debía, no cuánto
acierta.

Una pasada por los 16 escenarios de dev el 2026-12-22, con el código del commit «send doubtful verdicts back
for a second look»: 36 llamadas al modelo y 51.411 tokens. Se hizo en dos partes por el límite diario del
proveedor: `d15` y `d16`, dos horas y media después. Un intento intermedio, sin conexión, no llegó al modelo.
Las reglas, con ese mismo código.

| Quién decide | Los 12 primeros | Los 4 nuevos | Total | Veredictos | Llamadas a herramientas | De más | Rechazadas | Devueltas |
|---|---|---|---|---|---|---|---|---|
| Reglas | 10 | 3 | 13 de 16 | 7 de 8 | 32 | 2 | 0 | 0 |
| `gpt-oss-20b`, `a5` | 11 | 3 | 14 de 16 | 8 de 8 | 32 | 4 | 1 | 2 |

Un escenario y un veredicto de diferencia en una sola pasada no dicen que el modelo gane. El modelo completa
`d04`, `d12` y `d14`, que las reglas no; las reglas completan `d09` y `d16`, que el modelo no.

Lo que se arregló:

- `d15`: dice que no hay datos de ninguno de los dos electricistas, y sale el aviso. Acertó a la primera, así
  que no fue por la alarma. Lo más probable es que ayudara la definición de puntualidad, que desde `a5`
  acompaña a los resultados de la búsqueda.
- `d06`: aquí sí actuó la alarma. El modelo volvió a decir que no había datos de la plomera que «se demoró un
  poco en llegar», el código le devolvió la propuesta y contestó que no cumple, con esa frase como prueba.
- `d10`, `d11` y `d14`: con los oficios nombrados propone al cerrajero, al técnico de neveras y a los
  jardineros.

Lo que falla, `d09` y `d16`, es un error de esta versión. El modelo pregunta en qué zona de Santa Marta es el
trabajo, en vez de buscar. Al reescribir la primera instrucción se perdió «no los preguntes», que hablaba de la
zona y del presupuesto y que entró en `a2` justo por eso. Sin esas palabras preguntó la zona en 3 de los 28
escenarios medidos (`a1` y `a5`); con ellas, en ninguno de 48 (`a2`, `a3` y `a4`, contando test).

Lo que se ve en las conversaciones y no en la tabla:

- La alarma saltó dos veces y una era falsa: en `d15`, a las listas les suena a impuntual quien «tuvo que volver
  al otro día». El modelo mantuvo su respuesta, como debía, pero antes contestó con un mensaje que nombraba a los
  trabajadores, y el código lo rechazó. La propuesta quedó igual; el escenario necesitó dos llamadas más y gastó
  el doble de tokens que con `a4` (8.317, no 4.167).
- En `d04` volvió a buscar antes de preguntar, como en `a3`, y leyó reseñas que nadie había pedido. De ahí
  salen dos de las cuatro llamadas de más.
- En `d10` inventó una reseña («Siempre llega puntual y con herramientas completas»). No llegó a la propuesta,
  igual que las dos de `a4`: el código solo mira esos campos cuando la persona pidió algo que está en las
  reseñas.

### La versión `a6`

Cambia dos frases, por lo que falló en `a5`:

- La primera instrucción vuelve a decir «La zona y el presupuesto son opcionales, no los preguntes» (`d09` y
  `d16`). Comparado todo lo que lee el modelo en `a4` y en `a5`, era lo único que se había perdido. Una prueba
  exige ahora esas palabras, porque sin un modelo real ninguna otra vería el fallo.
- El aviso de la alarma terminaba en «Si tu respuesta era correcta, repítela», y en `d15` el modelo contestó con
  un mensaje. Ahora termina en «Después llama otra vez a proponer_opciones, con la misma propuesta si era
  correcta».

Una pasada por los 16 escenarios de dev el 2026-12-22, con el código del commit «tell the model again not to ask
for the zone»: 37 llamadas al modelo y 51.063 tokens. También en dos partes por el límite diario: `d06` a `d16`,
casi siete horas después. Las reglas, con ese mismo código.

| Quién decide | Los 12 primeros | Los 4 nuevos | Total | Veredictos | Llamadas a herramientas | De más | Rechazadas | Devueltas |
|---|---|---|---|---|---|---|---|---|
| Reglas | 10 | 3 | 13 de 16 | 7 de 8 | 32 | 2 | 0 | 0 |
| `gpt-oss-20b`, `a6` | 12 | 4 | 16 de 16 | 6 de 8 | 34 | 2 | 0 | 2 |

Es la primera pasada sin ningún escenario fallado, y dice menos de lo que parece. Son los escenarios con los que
se corrigió cada versión, y es una sola pasada: un agente que fallara uno de cada diez pedidos también sacaría
16 de 16 en casi una de cada cinco pasadas. Los fallos que se vieron están corregidos; que acierte siempre, no
se sabe.

Lo que se arregló: `d09` y `d16` ya no preguntan la zona. Propone a los dos albañiles para la gotera, y compara
a los tres plomeros por tarifa y experiencia. Con esas palabras en las instrucciones van 64 escenarios medidos
sin que pregunte la zona ni el presupuesto (`a2`, `a3`, `a4` y `a6`, contando test).

Lo que empeoró son los veredictos: 7 de 8 antes de revisar y 6 después.

- `d15`: había dicho bien que no hay datos de ninguno de los dos electricistas. Saltó la misma alarma falsa que
  con `a5`, y esta vez el modelo cambió: puso que uno no cumple, con «Bien, aunque tuvo que volver al otro día»
  como prueba. La persona lee la frase entera y puede juzgarla, pero el trabajador carga con una queja que su
  reseña no hace.
- `d06`: aquí la alarma tenía razón, y el modelo insistió en que no hay reseñas claras sobre la puntualidad de la
  plomera que «se demoró un poco en llegar».

Entre `a5` y `a6` la alarma devolvió cuatro propuestas: corrigió un veredicto, estropeó otro y dejó dos igual.
El saldo es cero, y cada vez cuesta una o dos llamadas. Tampoco alcanza para quitarla: las cuatro salen de los
mismos dos escenarios, y el caso por el que se puso, un «cumple» falso, no ha vuelto a aparecer. Con una pasada
de cada una no se sabe si influyó el cambio del aviso. Hay que medir ese paso aparte, con más reseñas.

Lo que se ve en las conversaciones y no en la tabla:

- En `d07` y `d10` inventó tres reseñas («Excelente trabajo, muy puntual y limpio», «Muy profesional y
  respetuoso» y «Siempre llega puntual y con las herramientas adecuadas»). Es la tercera versión seguida en que
  pasa. No llegaron a la propuesta, por lo mismo que en `a5`.
- En `d04` volvió a buscar antes de preguntar, con «¿Qué necesitas?» como consulta: la pregunta que debía
  hacerle a la persona. Es una de las dos llamadas de más. La otra es la segunda propuesta de `d15`.
- En `d15` el proveedor contestó con un HTTP 400 y el reintento salió bien, como en `d12` con `a4`.

El 2026-12-23 la versión `a6` pasó a la aplicación, con la conversación guardada y el tope de memoria. Un modelo
real contestó allí con ella el 2026-12-24, en dos conversaciones (`docs/AGENT_API.md`). Con los escenarios no se
ha vuelto a medir. Al repetir sin red las llamadas grabadas de esa pasada, con el código de hoy, los 17
turnos terminan igual: los mismos pasos, las mismas opciones con sus razones y reseñas, y los mismos avisos.
Solo cambian los precios, que ahora salen como en la página («45.000», y no «45 000»). Eso dice que el código
no cambió lo que hacía con ellas, no cómo contestaría el modelo.

Los escenarios y las palabras con las que el buscador de mentira encuentra a cada trabajador los escribió
Claude (un modelo de lenguaje de Anthropic) el 2026-12-21, después de escribir las reglas. Tras la
primera pasada se endurecieron dos, `d04` y `t04`: ahora el primer mensaje tiene que ser una pregunta.
Antes las reglas completaban 10 de 12 en dev y 6 de 8 en test. Las cifras comparan versiones del agente;
no dicen cómo le iría con clientes reales.

## Lo que falta

1. Escenarios de test nuevos para la cifra final, mejor escritos por una persona que no haya visto los de dev.
2. Medir aparte la segunda mirada, con más reseñas, para saber si la alarma ayuda o estorba.
3. Lo que falta en la aplicación (`docs/AGENT_API.md`).
