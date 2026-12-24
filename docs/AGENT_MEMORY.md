# Memoria de una conversación larga (IA-14)

Un modelo de lenguaje no recuerda nada: en cada llamada hay que volver a mandarle la
conversación entera, así que cada turno cuesta más que el anterior. El techo no es lo que el
modelo puede leer (131.072 tokens), sino la cuota gratuita: 8.000 tokens por minuto, que se
reparten las dos o tres llamadas de un turno.

Aquí se explica dónde se guarda la conversación con el agente (`docs/HIRING_AGENT.md`), qué
parte de ella lee el modelo en cada llamada y cómo se midió.

Estado (2026-12-23): están el guardado, la compactación y su evaluación. Los usan los endpoints del
agente, que nacen apagados (`docs/AGENT_API.md`).

| Fichero | Qué hace |
|---|---|
| `hiring_agent/memory.py` | Qué lee el modelo: el tope de tokens y las dos formas de acortar |
| `hiring_agent/store.py`, `models.py` | La conversación en PostgreSQL: un turno a la vez y con fecha de borrado |
| `ai_gateway/tokens.py` | El contador de tokens, el mismo de la pasarela (`docs/AI_GATEWAY.md`) |
| `hiring_agent/eval/memory.py` | La comparación de estrategias; la imprime `evaluate_agent_memory` |
| `purge_agent_conversations` | Borra las conversaciones viejas, en cada arranque |

## El registro y el contexto

- **El registro** tiene todos los mensajes: lo que escribió la persona, cada llamada a una
  herramienta y su resultado. Solo crece.
- **El contexto** es lo que se manda en una llamada: las instrucciones, las herramientas y lo
  que quepa del registro.

Mientras caben en 2.500 tokens, el registro va entero. Tres llamadas de ese tamaño, con lo que
contestan, llenan el minuto. Cuando la persona escribe y ya no cabe, el código lo acorta:

1. **Quita lo que devolvieron las herramientas en los turnos viejos.** Pesa mucho y se puede
   volver a pedir. De cada propuesta deja lo que vio la persona: a quién, en qué orden, con
   qué datos y el aviso, si lo hubo.
2. **Si no basta, convierte en notas los turnos más viejos**, de uno en uno, hasta que quepa.

El turno anterior no se toca mientras haya sitio, porque «ese» o «el segundo» hablan de él. Y
nunca se acorta a mitad de un turno: el modelo necesita lo que acaba de pedir.

Unas notas, de la conversación `m02` de la evaluación:

```
[Notas de la aplicación] Lo que dijo la persona y lo que hiciste hasta ahora, en orden y sin cambiar ningún dato. Lo que pidió o descartó sigue valiendo.
- Dijo: «Necesito un plomero, hay una fuga debajo del lavaplatos. Carlos Rueda no, que ya vino una vez y me quedó mal»
- Propusiste a 103, 102, en ese orden, para: «Arreglar una fuga debajo del lavaplatos»
- Dijo: «¿Jairo por qué cobra tan caro?»
- Dijo: «¿Y es cumplido?»
- Leíste las reseñas de 103.
- Dijo: «Uy no, entonces ese tampoco, no puedo esperar todo el día»
- Leíste las reseñas de 102.
- Propusiste a 102, en ese orden, para: «Arreglar una fuga debajo del lavaplatos»
Trabajadores de los que ya se habló:
102 Marta P., PLUMBER. Calificación 4,2, 35.000 pesos por hora, 6 años de experiencia.
103 Jairo S., PLUMBER. Calificación 4,9, 60.000 pesos por hora, 20 años de experiencia.
```

Las escribe el código, no un modelo:

- Lo que dijo la persona va con sus palabras; lo demás sale de los datos.
- Se escriben siempre desde el registro y no desde las notas anteriores, así que no se
  deforman con el tiempo.
- Si pasan de 2.500 caracteres, primero salen los pasos viejos del asistente y después lo más
  viejo que dijo la persona. Una búsqueda se puede repetir; lo que alguien contó, no.
- Una llamada que el código rechazó no aparece: no pasó.
- Las comillas « » que traiga un mensaje se cambian por otras, para que nadie escriba algo que
  parezca una nota de la aplicación.

## Dónde se guarda

En PostgreSQL, la base que la aplicación ya tiene.

- **No en el proceso.** El servicio gratuito de Render se duerme tras 15 minutos sin visitas y
  arranca de nuevo con cada despliegue.
- **No en Redis.** El gratuito de Render
  [pierde los datos en cada reinicio](https://render.com/docs/free) (leído el 2026-12-23). Uno
  de pago podría ir delante de PostgreSQL como caché, no en su lugar.
- **No en el proveedor del modelo**, que en algunas API puede guardar la conversación. La
  pasarela puede contestar un mensaje con un modelo y el siguiente con otro, y lo que cuenta
  una persona se borra aquí, cuando ella borra su cuenta o al cabo de un mes.

| Regla | Cómo |
|---|---|
| **Un mensaje a la vez.** Dos pestañas no reciben dos respuestas de la misma conversación | Se toma con un solo `UPDATE` condicionado. Un bloqueo de la base retendría una conexión los segundos que tarda el modelo |
| **Si el proceso muere, no se queda bloqueada** | Se libera a los 90 segundos. Si el turno solo iba lento y otro mensaje la tomó entre tanto, no escribe encima |
| **Un turno que se rompe no deja nada a medias** | Los mensajes y las notas se guardan al final, en una transacción |
| **Cada quien ve solo lo suyo** | La conversación de otra persona «no existe» |
| **Los datos personales, tapados** | Se guarda lo que leyó el modelo, con correos, enlaces, teléfonos, direcciones y documentos tapados (`intake/privacy.py`). Los nombres no se tapan |
| **No es para siempre** | Se borra tras 30 días sin mensajes, o con la cuenta |

Lo que la persona pidió y el código comprueba (las estrellas, la puntualidad...) no se guarda aparte: se
vuelve a sacar de sus mensajes. Con la conversación sí van los datos de los trabajadores, sus reseñas, a
quién devolvió la última búsqueda y qué veredictos ya se mandaron a revisar, para no repetirlo.

### Cuando los datos cambiaron

Entre un mensaje y el siguiente pueden pasar días. Antes de contestar se vuelven a leer de la base los
trabajadores de los que ya se habló (`memory.catch_up`). Si algo de lo que se enseña cambió, o si alguien
ya no puede recibir solicitudes:

- la propuesta se comprueba con los datos de hoy;
- las notas se escriben de nuevo con ellos;
- el modelo recibe un aviso, porque en el registro siguen los resultados que leyó aquel día:

```
[Aviso de la aplicación] Estos datos cambiaron desde el último mensaje. Valen los de esta lista y no los de antes:
- 101 Carlos R., PLUMBER. Calificación 4,8, 50.000 pesos por hora, 12 años de experiencia.
```

Si no cambió nada, no se dice nada. No se ha medido con un modelo si hace caso del aviso; lo que propone
sí lo comprueba el código.

## La evaluación

Ocho conversaciones inventadas de 6 a 8 turnos (`eval/data/long_conversations.json`), con lo que
hace el agente en cada turno ya escrito, y 37 datos que hay que recordar: que vive en un cuarto
piso, a quién descartó, cuánto puede pagar. Lo que devuelve un modelo no entra aquí, así que la
tabla sale igual siempre (2026-12-23; `python manage.py evaluate_agent_memory`):

| Estrategia | Qué lee el modelo de los turnos viejos | Datos que siguen | Tokens de la llamada, media |
|---|---|---|---:|
| `todo` | todo | 37 de 37 | 2.383 |
| `ventana` | nada: solo quedan los dos últimos turnos | 4 de 37 | 1.316 |
| `sin_resultados` | todo menos lo que devolvieron las herramientas | 37 de 37 | 2.126 |
| `resumen` | un resumen escrito por `gpt-oss-120b` | 37 de 37 | 1.615 |
| `notas` | las notas del código | 37 de 37 | 1.625 |

De esos tokens, 1.247 son las instrucciones y las herramientas de `a6`, que van siempre. Con `a3` eran 1.030.

El resumen del modelo no pierde ningún dato, pero en tres de las ocho conversaciones añadió algo
que nadie había dicho. En `m07` escribió que la persona eligió a Iván, cuando solo había
preguntado cuál de los dos era más barato. Además gasta otra petición de la cuota cada vez.

### Una conversación que no deja de crecer

Las ocho seguidas, como si fueran una sola. Tokens de la siguiente llamada y datos que siguen
en ella:

| Turnos | Registro entero | Sin resultados | Lo que manda la aplicación |
|---:|---:|---:|---:|
| 6 | 2.283 | 2.036 | 2.283 (5 de 5) |
| 13 | 3.770 | 3.040 | 2.343 (9 de 9) |
| 25 | 5.752 | 4.538 | 2.326 (19 de 19) |
| 37 | 7.598 | 6.078 | 2.494 (26 de 27) |
| 51 | 10.152 | 8.067 | 2.451 (34 de 37) |

Con 32 turnos, el registro entero ya no cabe en el minuto. Lo que manda la aplicación nunca pasa
de su tope y no pierde nada hasta los 25; a los 51 faltan 3 datos de 37.

### ¿Contesta bien el modelo?

Que un dato esté en lo que lee el modelo no quiere decir que lo use. Por eso `gpt-oss-20b`
contestó el último mensaje de cada conversación con cuatro de las estrategias, una vez cada una
(2026-12-23). Fue con las instrucciones de `a3`; con `a6` no se ha medido. Cuenta como buena la
respuesta que propone a quien toca, busca donde toca y describe el trabajo con lo que se contó:

| Estrategia | Bien | Llamadas | Tokens de entrada por llamada |
|---|---:|---:|---:|
| `todo` | 5 de 8 | 12 | 2.258 |
| `sin_resultados` | 5 de 8 | 11 | 1.907 |
| `notas` | 3 de 8 | 11 | 1.444 |
| `ventana` | 0 de 8 | 17 | 1.096 |

- **Quitar los resultados viejos no se notó:** acierta tantas como con todo, aunque no las mismas.
  Es lo primero que hace la aplicación.
- **Con las notas acierta menos**, aunque los datos están. En tres de los cinco fallos propone de
  más: a quien pasa del presupuesto (`m03`), a alguien cuando solo le preguntaron un precio
  (`m07`) y a quien ya había quedado descartado (`m08`). Por eso son el último recurso.
  Cada uno de esos cinco casos lo falla también `todo` o `sin_resultados`.
- **Con los dos últimos turnos no acertó ninguna**, y gastó más llamadas: en `m01`, `m02` y `m05`
  volvió a buscar lo que ya había encontrado.
- La primera versión de las notas traía a todos los trabajadores encontrados y sacó 2 de 8: el
  modelo proponía a varios de esa lista. Ahora solo están aquellos de los que se habló.

Son ocho casos y una pasada: la diferencia entre 5 y 3 puede ser suerte. El resumen escrito por
un modelo no se midió aquí.

## Cómo repetirla

```bash
python manage.py evaluate_agent_memory                       # sin red, unos segundos
python manage.py evaluate_agent_memory --mode answers \
  --strategies todo,sin_resultados,notas --json respuestas.json   # con el modelo de LLM_MODEL
```

La segunda hace unas 12 peticiones por estrategia y guarda cada respuesta: si se acaba la cuota
del día, la misma orden sigue después donde se quedó.

## Lo que falta

1. Conversaciones nuevas, escritas por otra persona, para una cifra final. Estas ocho ya
   sirvieron para ajustar las notas.
2. Medir con `a6` si el modelo contesta bien con cada estrategia. Son unas 12 peticiones por estrategia.
3. En una conversación larga, un mensaje de tres llamadas no siempre cabe en el minuto: la pasarela
   aparta además 1.024 tokens para cada respuesta. Entonces el agente espera unos segundos y, si no
   basta, lo terminan las reglas (`docs/AGENT_API.md`, «El minuto»).
