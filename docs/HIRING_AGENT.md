# Agente que contrata contigo (IA-04)

La persona cuenta qué necesita. El agente busca, compara y propone hasta tres trabajadores, con una
razón para cada uno y el borrador de la solicitud. No contrata: la persona elige y confirma.

Estado (2026-12-21): está el núcleo, con sus escenarios y una línea base sin modelo. Todavía no se
ha medido con un modelo real, no tiene endpoint ni pantalla, y la aplicación no lo usa.

| Fichero | Qué hace |
|---|---|
| `hiring_agent/loop.py` | El bucle: el modelo pide una herramienta, el código decide si se ejecuta |
| `hiring_agent/tools.py` | Las tres herramientas y la comprobación de cada llamada |
| `hiring_agent/prompts.py` | Las instrucciones y su versión (`a1`) |
| `hiring_agent/deciders.py` | Quién decide el siguiente paso: un modelo real o las reglas |
| `hiring_agent/eval/` | Los veinte escenarios, los trabajadores inventados y el corredor |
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
| **Tiene un límite.** Seis llamadas al modelo por turno y tres herramientas por respuesta; una búsqueda repetida no se ejecuta otra vez | `loop.py` |
| **El texto ajeno es un dato.** Las bios y reseñas que le hablan al asistente se retienen | `mcp_server/untrusted.py` |
| **Los datos personales se tapan** antes de llegar al modelo y también en lo que el modelo escribe | `intake/privacy.py` |

Cuando una llamada se rechaza, el error le dice al modelo qué cambiar, y puede corregirse en el
mismo turno.

La comprobación de las razones solo mira números. «Muy puntual» no se comprueba, y un número que
coincide por casualidad con otro dato del trabajador pasa.

### Por qué no usa el servidor MCP

El servidor MCP (`docs/MCP_SERVER.md`) es para asistentes de fuera: habla con la API por HTTP y
necesita el paquete `mcp`, que no se instala en Render. El agente corre dentro del backend. Comparten
el filtro de texto ajeno, las zonas y los nombres de las herramientas de lectura. La diferencia es la
herramienta que escribe: allí `crear_solicitud_servicio` pregunta en el cliente MCP; aquí no existe.

## La evaluación

Veinte escenarios (`hiring_agent/eval/data/scenarios.json`): 12 de dev, para ajustar el prompt, y 8 de
test, que solo se reportan. Los trabajadores son inventados y el buscador es de mentira, para que un
cambio en las cifras venga del agente y no de la búsqueda. Hay pedidos claros, vagos, fuera de tema, de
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

Falla donde hace falta decidir: preguntar cuando el pedido es vago (`d04`, `t04`), leer reseñas para saber
quién es puntual o limpio (`d06`, `t06`), ordenar por precio (`d12`) y buscar de nuevo con menos filtros
(`t05`).

Los escenarios y las palabras con las que el buscador de mentira encuentra a cada trabajador los escribió
Claude (un modelo de lenguaje de Anthropic) el 2026-12-21, después de escribir las reglas. Tras la
primera pasada se endurecieron dos, `d04` y `t04`: ahora el primer mensaje tiene que ser una pregunta.
Antes las reglas completaban 10 de 12 en dev y 6 de 8 en test. Las cifras comparan versiones del agente;
no dicen cómo le iría con clientes reales.

## Lo que falta

1. Medirlo con un modelo real, primero en dev. Cada llamada manda unos 4.000 caracteres entre
   instrucciones, herramientas y conversación (la media de la línea base).
2. Conectar las herramientas al buscador y a las reseñas reales, guardar la conversación y exponer el
   endpoint.
3. El paso de la persona: elegir, editar la descripción y confirmar. Ahí, y solo ahí, se crea la orden,
   con el serializer de siempre.
4. La pantalla.
