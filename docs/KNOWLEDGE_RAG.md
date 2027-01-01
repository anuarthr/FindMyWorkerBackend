# Preguntas con fuentes (IA-13)

Una persona pregunta «¿cuánto dura la garantía de una reparación?» y recibe los pasajes que lo contestan, copiados de su fuente y con el enlace para comprobarlos. Si las fuentes no lo dicen, recibe «No lo encuentro en las fuentes».

Es un RAG (buscar en fuentes antes de contestar) en dos etapas, cada una con su ruta:

1. **Los pasajes** (`POST /api/knowledge/`): busca y copia. Ningún modelo redacta, así que no puede inventar una frase. Sí puede traer un pasaje que no contesta, o contestar cuando debía callar.
2. **La respuesta redactada** (`POST /api/knowledge/answer/`): un modelo escribe unas pocas frases con esos pasajes y cita de dónde sale cada una. Antes de enseñarla, el código comprueba las citas y las cifras, y otro modelo lee cada frase junto a lo que cita. Está apagada por defecto y puede equivocarse: ver «La respuesta redactada».

Es información general y no asesoría legal, y cada respuesta lo dice.

## Resultados de la búsqueda

60 preguntas en español de Colombia: 40 con respuesta en las fuentes y 20 sin ella. La mitad (dev) sirvió para elegir y la otra (test) solo para contar cómo quedó. Medido con PostgreSQL 15 en la CI el 2026-12-23, commit `81be8d1`, [ejecución 51368492168](https://github.com/anuarthr/FindMyWorkerBackend/actions/runs/51368492168). Entre paréntesis, el intervalo del 95 % al volver a sortear las preguntas.

**En resumen:**

- **Los vectores solos no ganan** a la búsqueda por palabras: en test la diferencia es de +0,086, y el intervalo incluye el 0.
- **Las dos juntas sí ganan** a las palabras: +0,131 en test, con el 0 fuera del intervalo. Frente a los vectores solos no hay diferencia demostrada.
- **Producción empieza sin vectores**, así que hoy le toca la fila de «palabras»: entre los 5 primeros pasajes trae el 65 % de los que sirven.
- **Saber callar es lo más flojo.** Con palabras, de cada 10 preguntas sin respuesta calla en 7, y en las otras 3 enseña pasajes que no contestan. También deja sin respuesta 7 de cada 20 que sí la tenían.
- El coseno parecía mejor para decidir cuándo callar (0,825 en dev), pero en test bajó a 0,600, peor que las palabras.

Qué trae cada búsqueda, con las 20 preguntas de test que tienen respuesta:

| Búsqueda | Recall@5 | MRR@10 | NDCG@5 |
|---|---|---|---|
| palabras | 0,650 (0,450 a 0,850) | 0,495 (0,318 a 0,671) | 0,495 (0,315 a 0,669) |
| vectores | 0,667 (0,475 a 0,850) | 0,571 (0,387 a 0,750) | 0,580 (0,393 a 0,759) |
| las dos (RRF) | 0,692 (0,492 a 0,875) | 0,611 (0,417 a 0,797) | 0,625 (0,435 a 0,805) |

Recall@5 es la parte de los pasajes que sirven que sale entre los 5 primeros. MRR@10 premia que el primero que sirve salga arriba. NDCG@5 valora el orden de los 5 y distingue el pasaje que contesta del que solo ayuda.

| Diferencia de NDCG@5 | dev | test |
|---|---|---|
| vectores menos palabras | -0,006 (-0,133 a +0,123) | +0,086 (-0,043 a +0,226) |
| las dos menos palabras | +0,092 (+0,018 a +0,175) | +0,131 (+0,043 a +0,236) |
| las dos menos vectores | +0,098 (+0,013 a +0,190) | +0,045 (-0,020 a +0,121) |

Cuándo contesta, con las 30 preguntas de cada mitad:

| Quién decide | Mínimo | Mitad | Contesta cuando debe | Calla cuando debe | Media de las dos |
|---|---|---|---|---|---|
| palabras | 1,72 | dev | 0,70 | 0,70 | 0,700 |
| palabras | 1,72 | test | 0,65 | 0,70 | 0,675 |
| coseno | 0,849 | dev | 0,85 | 0,80 | 0,825 |
| coseno | 0,849 | test | 0,60 | 0,60 | 0,600 |

En dev, el orden: palabras 0,551 de NDCG@5, vectores 0,545 y las dos 0,643.

### Lo que estas cifras no demuestran

- **Las preguntas no son de usuarios.** Las escribió Claude el 2026-12-23, antes de programar la búsqueda (en git están en un commit anterior), y Claude eligió también las fuentes y qué pasaje contesta cada una. Quien escribe la pregunta y la respuesta tiende a usar palabras parecidas, y eso favorece a la búsqueda por palabras.
- **Son pocas:** 20 con respuesta y 10 sin respuesta en cada mitad. Un cambio de una sola pregunta sin respuesta mueve la abstención 0,10.
- **Son 77 pasajes.** Con miles habría más pasajes parecidos entre sí y las cifras serían otras.
- **El modelo medido no es el de producción.** Los vectores de las tablas son de multilingual-e5-small, el que ya estaba en el equipo. bge-m3, el que usaría producción, no se ha medido: falta la clave.
- **Las palabras de la calle se pierden.** «¿Cuánto dura la garantía de un arreglo?» no llega al mínimo y «de una reparación» sí: las fuentes dicen «reparación», y la búsqueda por palabras no sabe que es lo mismo. Una prueba lo deja escrito (`knowledge/tests/test_retrieval.py`).
- No mide si la persona entiende el pasaje ni si le resuelve el problema.

## Cómo funciona

```
pregunta ─> sin datos personales ─┬─> por palabras (PostgreSQL, español) ──┐
                                  └─> por vectores (pgvector), si hay clave ┴─> RRF ─> ¿llega al mínimo? ─> pasajes
                                                                                            └─ no ─> «No lo encuentro»
```

| Pieza | Dónde |
|---|---|
| Fuentes en Markdown, con título, enlace y fecha de lectura | `knowledge/corpus/` |
| Corte en pasajes: una sección de cada fuente | `knowledge/sources.py` |
| Tabla con el texto, el índice de palabras y el vector | `knowledge/models.py` |
| Carga en cada arranque; sin cambios no escribe nada | `knowledge/loading.py`, `load_knowledge` |
| Búsqueda: `retrieve(question, limit)` | `knowledge/retrieval.py` |
| Proveedor de vectores | `knowledge/embeddings.py` |
| Preguntas, vectores guardados y medición | `knowledge/eval/`, `evaluate_knowledge` |

**Por palabras.** La búsqueda de texto completo de PostgreSQL en español. Un pasaje no necesita tener todas las palabras de la pregunta, y cada palabra pesa más cuanto más rara es en las fuentes. Las tildes dan igual: se quitan en los dos lados antes de reducir cada palabra a su raíz.

**Por vectores.** Un modelo convierte cada texto en una lista de números, y dos textos que dicen algo parecido quedan cerca aunque no compartan palabras.

**La unión.** Las notas de las dos listas no se pueden comparar, así que se juntan por posición (Reciprocal Rank Fusion, con k = 60, el valor que ya usaba `users/search_eval`).

### Cuándo dice que no lo encuentra

Se contesta solo si el mejor pasaje llega a un mínimo. El mínimo se eligió con las 30 preguntas de dev: el que da la mejor media entre contestar cuando debe y callar cuando debe y, si hay empate, el más alto. Contestar siempre, o nunca, daría 0,5.

Con vectores decide el coseno, pero solo si el mínimo de ese modelo está medido (`MIN_COSINE`), porque la escala de cada modelo es distinta. Mientras tanto decide la nota por palabras (`MIN_WORD_SCORE`).

## Las fuentes

- **FindMyWorker** (15 textos): cómo se busca, se pide, se acuerda el precio, se cancela, se califica. Cada afirmación se leyó en el código el 2026-12-23, y la cabecera de cada texto dice en qué ficheros. Si cambia ese código, hay que cambiar el texto.
- **Ley 1480 de 2011, Estatuto del Consumidor** (27 artículos, algunos en fragmentos): copiada de la compilación de la Secretaría del Senado, que decía «Última actualización: 15 de diciembre de 2026», y comparada con la copia de Función Pública. Los títulos de las secciones son nuestros; el texto, literal. La cabecera de cada artículo dice qué parte se copió.
- **Sentencia C-192 de 2026**, solo la decisión, porque cambia cómo se lee el plazo de devolución del artículo 47.

Las dos copias oficiales difieren en dos puntos: Función Pública no recoge el cambio de la Ley 2439 de 2024 al artículo 47, y en el artículo 56, numeral 3, la del Senado trae la corrección del Decreto 2184 de 2012. En los dos se usó la del Senado. Quedaron fuera las notas editoriales del Senado, que tienen derechos de autor, y partes derogadas o discutidas (entre ellas el artículo 24 y dos numerales del 58).

Las normas se pueden reproducir según el artículo 41 de la [Ley 23 de 1982](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=3431): «Es permitido a todos reproducir la Constitución, leyes, decretos, ordenanzas, acuerdos, reglamentos, demás actos administrativos y decisiones judiciales, bajo la obligación de conformarse puntualmente con la edición oficial, siempre y cuando no esté prohibido.»

Las leyes cambian: `read_on` dice cuándo se leyó cada una, y nada avisa si después se reforma.

## Por qué pgvector y no una base vectorial aparte

- **Ya hay un PostgreSQL.** pgvector es una extensión suya y Supabase la ofrece. Otra base sería otra cuenta, otra clave, otro servicio que vigilar y otra copia que mantener al día.
- **Las dos búsquedas viven juntas.** El texto, las palabras y el vector están en la misma fila: se cargan y se borran en una sola transacción, y no pueden desajustarse.
- **El tamaño no pide más.** Son 77 vectores de 1.024 números, unos 0,3 MB.

Una base vectorial dedicada tendría sentido con muchos millones de vectores o si la búsqueda tuviera que crecer aparte del resto de la aplicación.

### Búsqueda exacta

pgvector compara la pregunta con todos los pasajes. Según su [documentación](https://github.com/pgvector/pgvector), leída el 2026-12-23, esa es su forma de buscar por defecto y encuentra siempre los más cercanos. Un índice HNSW es más rápido a cambio de perder alguno, ocupa memoria y hay que mantenerlo.

La documentación no dice a partir de cuántas filas compensa. Nuestra estimación, sin medir: el trabajo crece en línea recta con las filas, y cada vector ocupa unos 4 KB. Con 10.000 pasajes son unos 40 MB por pregunta, y con 100.000 unos 400 MB, que ya no caben cómodos en la memoria de una base pequeña. Antes de unas decenas de miles no hay motivo. Llegado el momento, se mide el tiempo real y cuántos pasajes correctos pierde el índice.

## El endpoint

`POST /api/knowledge/`, con sesión y 20 preguntas por minuto y usuario.

```json
{"question": "¿Cuánto dura la garantía de una reparación?"}
```

```json
{
  "answered": true,
  "message": "",
  "mode": "words",
  "passages": [
    {"key": "...", "kind": "ley", "title": "...", "section": "...", "text": "...", "url": "...", "read_on": "2026-12-23"}
  ],
  "notice": "Son textos copiados de sus fuentes, con el enlace para comprobarlos. Es información general y no asesoría legal."
}
```

Sin respuesta, `answered` es `false`, `passages` viene vacío y `message` dice «No lo encuentro en las fuentes.». `mode` es `words` o `hybrid`. La pregunta tiene entre 5 y 500 caracteres.

Solo lee, pero es un POST para que la pregunta no quede en la dirección ni, con ella, en los registros de acceso. La pregunta no se guarda. Antes de buscar o de mandarla fuera se tapan los correos, enlaces, teléfonos, direcciones y números de documento que reconoce `intake.privacy.redact`. **No los reconoce todos:** pasan los nombres de personas, un fijo sin indicativo («421 1234») o una dirección escrita sin «#» («carrera 5 12-34»).

Los enlaces de los textos de FindMyWorker llevan al fichero en la rama `master` de GitHub: funcionan desde que se mergee este cambio.

## La respuesta redactada

`POST /api/knowledge/answer/`, con sesión, el mismo cuerpo que la búsqueda y 5 preguntas por minuto y usuario.

```json
{
  "status": "written",
  "sentences": [{"text": "...", "passages": ["ley-1480/articulo-08#3"]}],
  "review": "passed",
  "passages": [{"key": "ley-1480/articulo-08#3", "text": "..."}],
  "notice": "..."
}
```

| `status` | Cuándo | `sentences` | `passages`, con la forma de `/api/knowledge/` |
|---|---|---|---|
| `written` | el modelo contestó, y su respuesta pasó las comprobaciones y la revisión | sí | los que leyó, hasta 5 |
| `not_in_sources` | leyó los pasajes y no contestan, o no hay ninguno | no | los que leyó |
| `unavailable` | apagada, sin clave, sin cuota, con un fallo de uno de los modelos, o con una respuesta que no pasó las comprobaciones o la revisión | no | los que enseña la búsqueda sola, que pueden ser ninguno |

`review` dice qué opinó el modelo que revisa: `passed` llega con `written`, y `failed` con `unavailable`. Es `null` si no leyó nada, porque no había qué leer, porque falló o porque la revisión está apagada.

`GET /api/knowledge/answer/` da `{"available": true}` si está encendida y con clave. Una cuota gastada no la cambia, porque vuelve sola. La web lo pregunta al abrir la página, para avisar antes de que la pregunta va a un modelo.

### Cómo funciona

```
pregunta ─> los 5 mejores pasajes ─> ¿ya se contestó esta semana? ─ sí ─> la misma respuesta
                                              └─ no ─> modelo que escribe ─> comprobaciones ─> modelo que revisa ─> respuesta
```

Antes de preguntar a cada modelo, la pregunta espera si falta sitio en el minuto.

| Pieza | Dónde |
|---|---|
| Quién contesta qué, la caché y la espera | `knowledge/answers.py` |
| Las instrucciones, el esquema y las comprobaciones | `knowledge/writing.py` |
| Comparar cifras, plazos y artículos | `knowledge/figures.py` |
| Quien revisa: sus instrucciones, su esquema y qué detiene una respuesta | `knowledge/review.py` |
| Los modelos de Groq y su cupo: `gpt-oss-120b` escribe y `gpt-oss-20b` revisa | `ai_gateway/routes.py`, rutas `knowledge` y `knowledge_review` |
| Respuestas grabadas, lectura y medición | `knowledge/eval/answers.py`, `evaluate_answers` |
| Lo mismo, de la revisión | `knowledge/eval/review.py`, `evaluate_review` |

La pregunta y los pasajes van entre etiquetas que su texto no puede cerrar, y las instrucciones dicen que son datos. El modelo contesta con un esquema fijo: si los pasajes contestan la pregunta y, si es así, de 1 a 4 frases, cada una con los números de los pasajes que cita.

**Lo que comprueba el código, frase por frase:**

- cita al menos un pasaje, y solo de los que recibió;
- sus cifras están en los pasajes que cita: los números, en cifra o en letra; los plazos con su unidad y con «hábiles» o «calendario»; los artículos y las leyes como tales, así que un 47 suelto no vale por «artículo 47»;
- no lleva enlaces y no pasa de 400 caracteres.

**Si una frase falla, se descarta la respuesta entera** y llega `unavailable`. Quitar solo esa frase sería peor: puede ser la excepción que cambia lo que dicen las demás, y nadie sabría que falta.

**Lo que el código no puede comprobar** es el sentido. Una frase sin cifras que diga lo contrario que su pasaje, o que se salte una condición, pasa. La revisión lo intenta, y todavía ve poco: ver «Otro modelo la revisa».

Se guarda en la caché durante una semana la respuesta con la huella (hash) de la petición, no la pregunta. Los fallos no se guardan.

Cada respuesta deja una traza sin ningún texto: qué pasajes encontró la búsqueda, cuáles citó el modelo, cuánto tardó cada paso y, si no hubo respuesta, por qué, incluida la comprobación que no pasó (`docs/AI_TRACES.md`).

### Resultados

Las 30 preguntas de dev, con `gpt-oss-120b` y las instrucciones `r1`: 29 llamadas, una el 2026-12-23 y 28 el 2026-12-24 (la otra pregunta no encuentra ningún pasaje, así que no se pregunta). Las frases las leyó Claude contra los pasajes que citan, el 2026-12-24.

**¿La cita sostiene la frase?** 23 frases, en 15 respuestas:

| | Frases | Respuestas, por su peor frase |
|---|---:|---:|
| Sí, entera | 17 (74 %) | 10 |
| En parte: deja fuera una condición o dice algo parecido | 4 (17 %) | 3 |
| No: lo principal no está en lo que cita | 2 (9 %) | 2 |

Las dos que no:

- «No, el contrato no puede excluir la responsabilidad del productor o proveedor...» cita la definición de garantía, que no lo dice. Lo dicen los artículos 42 y 43, que la búsqueda no trajo. El modelo lo dedujo.
- «Todos los actores, incluida la entidad financiera, deben cumplir con ese término» es cierto, pero cita la sentencia y está en el artículo 47.

En las que quedan a medias falta, por ejemplo, que para la devolución en 15 días hay que haber devuelto el producto. Las notas están en `knowledge/eval/data/answers-dev-labels.json`.

Ninguna de estas seis frases la paró el código: en todas las cifras eran correctas. Al revés, la única respuesta que descartó en la primera pasada estaba bien («sube la tarifa a mitad del trabajo» contaba como una cantidad). Ese fallo se corrigió, y las cifras de esta sección son con la corrección.

**Con preguntas nuevas sale parecido.** El 2026-12-30 se le hicieron las 30 preguntas de test y otras 30 escritas ese día, y contestó 36. Claude leyó sus 50 frases el 2026-12-31: 39 están enteras en lo que citan (78 %), 10 en parte (20 %) y una no (2 %). Por respuesta, según su peor frase, son 27, 8 y 1.

### Otro modelo la revisa

Más o menos una de cada cuatro frases no está entera en lo que cita (6 de 23 y 11 de 50), y el código no tiene cómo verlo. Por eso, antes de enseñar una respuesta, `gpt-oss-20b` lee cada frase con los pasajes que cita, y solo con esos, y dice si dicen lo mismo (`yes`), solo una parte (`partly`) o no (`no`). **Si una frase no es `yes`, la respuesta no se enseña** y llegan los pasajes, como cuando no hay redacción.

**Con frases nuevas no le gana a contar palabras.** Encuentra 4 de las 11 con algo mal, cuando al afinarlo encontraba 23 de 27. Las cifras están más abajo.

- **No es el modelo que escribe.** Son de la misma familia, así que pueden equivocarse en lo mismo.
- **Tiene que copiar del pasaje las palabras que sostienen la frase**, y el código las busca en él. Un `yes` con palabras que no están cuenta como `no`.
- **Antes de decidir, escribe qué condiciones pone el pasaje y cuáles calla la frase.** El código no mira esas listas: están para que las busque, porque lo que más se le escapaba era una condición que faltaba.
- **Si no se le puede preguntar, no se enseña nada.** Lo redactado se queda en la caché, así que al repetir la pregunta solo se gasta la revisión.

Se mide con dos grupos de frases que no se mezclan:

- **Para afinar, 71 frases:** las 23 de dev y 48 inventadas (`knowledge/eval/data/review-cases.json`), 21 de ellas con un error puesto a propósito: una condición que falta, lo contrario de lo que dice el texto, algo añadido o una cita equivocada. Con ellas se eligieron las instrucciones, el modelo y qué detiene una respuesta.
- **Para medir, las 50 de las preguntas nuevas.** Claude las marcó con el revisor ya elegido y antes de preguntarle. A él se le preguntó una sola vez (2027-01-01).

Con las de afinar (2026-12-31), frente a lo que marcó Claude:

| | Encuentra las que tienen algo mal | Acusa a las que están bien | Acuerdo (kappa) |
|---|---:|---:|---:|
| **Las 71 frases** | 23 de 27 (85 %, de 68 a 94) | 5 de 44 (11 %, de 5 a 24) | 0,73 |
| Solo las 23 que escribió el modelo | 4 de 6 (67 %, de 30 a 90) | 3 de 17 (18 %, de 6 a 41) | 0,47 |
| Las 71, sin modelo: contar palabras en común | 21 de 27 (78 %, de 59 a 89) | 15 de 44 (34 %, de 22 a 49) | 0,41 |

Entre paréntesis va el intervalo del 95 %. Kappa es 1 si coinciden siempre y 0 si coinciden lo que daría el azar. «Sin modelo» es dar por buena una frase si comparte al menos el 75 % de sus palabras con lo que cita, que es el corte que mejor sale con estas mismas frases.

Se probaron tres versiones de las instrucciones. La primera encontraba 20 de las 27 y acusaba a 2: se le escapaban condiciones que faltaban, y la tercera caza más a cambio de acusar a tres más. Se prefirió así porque una acusación falsa solo cambia la respuesta por sus pasajes. `gpt-oss-120b`, con esa tercera versión, empata: 23 y 5.

Con las 50 nuevas, todas escritas por el modelo y que nadie había mirado al elegirlo:

| | Encuentra las que tienen algo mal | Acusa a las que están bien | Acuerdo (kappa) |
|---|---:|---:|---:|
| **El revisor** | 4 de 11 (36 %, de 15 a 65) | 8 de 39 (21 %, de 11 a 36) | 0,15 |
| Sin modelo: contar palabras en común | 4 de 11 (36 %, de 15 a 65) | 10 de 39 (26 %, de 15 a 41) | 0,10 |

**La cifra de afinar no se repitió.** Lo más probable es que aquellas frases fueran más fáciles: de las 27 con algo mal, 21 llevaban un error puesto a propósito, y de esas encontró 19. De las 6 que eran de un modelo encontró 4.

**Lo que más se le escapa es de quién habla el pasaje.** De las 7 que dio por buenas, 5 dicen algo que está en el pasaje, pero de otra persona o de otro caso: le dicen al cliente que puede borrar unas horas que solo puede borrar el trabajador, o aplican a una causa la condición que la ley pone a otra.

De las 8 que acusó sin que Claude viera nada mal, en 4 dice que falta una condición. Ahí puede tener razón él, y lo dirán las marcas de personas.

**Por respuestas ayuda algo, o puede ser azar.** De las 36, 9 tienen alguna frase que no está entera en lo que cita (25 %). Con la revisión se enseñan 25, y 4 de ellas son de esas (16 %). A cambio, no se enseñan 6 de las 27 que estaban bien. Una diferencia así sale por azar una vez de cada diez (prueba exacta de Fisher, p = 0,10).

**La revisión se queda, pero no basta para encender la redacción.** Se queda porque, cuando acusa sin razón, la persona recibe los pasajes y no un error. Estas 50 frases ya están vistas: para medir a otro revisor hacen falta otras.

**Lo que no demuestra:**

- **Las marcas son de Claude**, que también inventó las 48 frases. Faltan las de personas: `evaluate_review --page` escribe la página donde se marcan las 50 nuevas, sin decir qué contestó nadie.
- **Son pocas frases.** Encontrar 4 de 11 cuadra con un revisor que encuentre el 15 % y con uno que encuentre el 65 %.
- **No contesta siempre lo mismo.** Con la segunda versión, al preguntar dos veces por las mismas 27 frases cambió de `yes` a otra cosa, o al revés, en 5.
- **Algunas llamadas fallan.** También con la segunda versión, 2 de 44 volvieron con un JSON que no valía. Con la elegida, ninguna de 67. Cuando pasa, no se enseña nada.

### Quién decide callar

La búsqueda calla si ningún pasaje llega a su mínimo. Con un modelo que lee los pasajes hay otra opción: mandárselos siempre y que lo diga él. Las dos, con las mismas respuestas grabadas:

| Quién decide | Contesta, de 20 | Contesta bien | Todo respaldado | Calla, de 10 | Llamadas, de 30 |
|---|---:|---:|---:|---:|---:|
| la búsqueda sola (enseña pasajes) | 14 | | | 7 | 0 |
| el mínimo y después el modelo | 12 | 12 | 10 | 10 | 17 |
| **el modelo, siempre** | 15 | 14 | 10 | 10 | 29 |

«Contesta bien» es que dice lo que se preguntó y sus citas lo sostienen; puede faltarle una condición.

**Se pregunta siempre al modelo.** Contesta bien dos preguntas más y calla igual. Tiene dos costes:

- **Las tres respuestas que añade son las más flojas:** dos contestan bien pero dejan fuera una condición (y una de ellas cita mal su segunda frase), y la tercera es la del contrato, que no está en su cita. Con el mínimo delante no habría salido ninguna frase sin respaldo.
- **Gasta 12 llamadas más de cada 30.** Las preguntas que no tienen que ver también gastan una, salvo que no compartan ninguna palabra con las fuentes.

`/api/knowledge/` no cambia: sigue con su mínimo, porque ahí nadie lee los pasajes antes de enseñarlos. Lo mismo vale para `unavailable`.

De las 5 preguntas con respuesta en las que el modelo calló, en ninguna había recibido el pasaje que la contiene. El límite ahí es la búsqueda, no la redacción.

### Lo que estas cifras no demuestran

- **Quién decide callar se eligió con las preguntas de dev**, las mismas que se miraron al escribir las instrucciones y las comprobaciones. De las nuevas solo se ha leído si la cita sostiene cada frase, no si el modelo debía callar.
- **Claude escribió las preguntas y leyó las respuestas.** No las ha leído una persona ni un abogado.
- **Callar en 10 de 10 no es callar siempre:** con 10 preguntas, el intervalo del 95 % va del 69 % al 100 %.
- **Es una sola pasada.** El mismo modelo puede redactar distinto la próxima vez.
- **No se ha atacado al modelo real** con preguntas que intentan darle órdenes. Las pruebas solo comprueban cómo se arma la petición y qué se acepta.

### Cuántas respuestas caben

La cuota gratuita de Groq es **de toda la aplicación, no de cada persona**. Medido con las 29 llamadas reales (2026-12-23 y 2026-12-24):

| | Tokens |
|---|---:|
| Gasta una respuesta, con la pregunta | 1.478 de mediana, 2.023 como máximo |
| Se apartan antes de preguntar | 2.454 de mediana, 3.197 como máximo |

- **Por minuto, 2 o 3 respuestas seguidas.** De los 8.000 tokens del modelo, la redacción puede usar 5.200, y el resto se deja para una petición de «Cuéntame qué pasa». Poniendo las llamadas reales en fila, desde cada una de las 29, entran 2 en 17 casos y 3 en 12.
- **Por día, 40 como máximo** (`KNOWLEDGE_DAILY_REQUEST_LIMIT`). Por tokens cabrían unas 134, así que mandan las peticiones. El tope cuenta todas las llamadas de las últimas 24 horas a ese modelo: si «Cuéntame qué pasa» lo usó 10 veces como respaldo, quedan 30. A cambio, a esa función le quedan siempre 50.
- Una pregunta repetida con los mismos pasajes no gasta nada durante una semana.

**Si solo falta sitio en el minuto, la pregunta espera hasta 20 segundos** (`wait_for_room`, en `docs/AI_GATEWAY.md`) y después se hace. No espera si va a tardar más, si se acabó el día o si el modelo está fallando. Sí espera si fue Groq quien dijo que no había sitio y faltan menos de 20 segundos. Espera una pregunta a la vez: a las demás, y a la que no le alcanza, les llega `unavailable` con los pasajes de la búsqueda. Una que espera y se contesta no cuenta en el panel como rechazada.

El modelo tardó 0,5 segundos de mediana y 0,8 como máximo, medido desde un equipo local y no desde Render.

**La revisión gasta otra llamada**, a `gpt-oss-20b`, que tiene su propia cuota y es también el modelo de «Cuéntame qué pasa» y del asistente. Medido con las 31 llamadas de afinar (2026-12-31), gasta 1.669 tokens de mediana y 2.650 como máximo, y tarda 1 segundo de mediana y 1,7 como máximo.

- **Por minuto, casi siempre 2.** Con las llamadas en fila, desde cada una de las 31, entra 1 en 3 casos, entran 2 en 22 y 3 en 6. Es menos que lo que cabe al escribir, así que manda la revisión.
- **Por día, 40 como máximo**, con el mismo tope: si ese modelo ya lleva 40 llamadas, de cualquiera, la ayuda enseña solo los pasajes.
- Si falta sitio en el minuto espera hasta 10 segundos. Escribir y revisar, con las dos esperas y los dos modelos tan lentos como se les permite, son 54 segundos: menos de los 60 que espera la web.

### Encender la redacción

1. En Render, `LLM_API_KEY` con la clave de Groq y `LLM_BASE_URL` en su dirección. Son las mismas de «Cuéntame qué pasa».
2. `KNOWLEDGE_ANSWERS=True`. Opcional: `KNOWLEDGE_DAILY_REQUEST_LIMIT`, 40 si no se pone; por encima de 90 no cambia nada. La revisión va encendida, aunque deja pasar más de la mitad de las frases con algo mal; con `KNOWLEDGE_REVIEW=False` las respuestas se enseñan sin ella.
3. Con sesión, `GET /api/knowledge/answer/` tiene que dar `{"available": true}`.
4. Lo que gasta y lo que falla sale en el panel de la pasarela, rutas `knowledge` y `knowledge_review`.

Para apagarla, `KNOWLEDGE_ANSWERS=False`. La búsqueda sigue igual.

Encendida, la pregunta y los pasajes salen hacia Groq, con lo que se reconoce como dato personal ya tapado y con los límites que dice «El endpoint».

### Repetir la medición de las respuestas

```bash
python manage.py evaluate_answers              # las cifras de las respuestas grabadas, sin red ni base
python manage.py evaluate_answers --retrieved  # lo que da la búsqueda para cada pregunta; necesita PostgreSQL
python manage.py evaluate_answers --ask        # pregunta lo que falte; gasta cuota de Groq
```

Las pruebas repiten la primera en la CI. Si cambian las instrucciones, un texto de `corpus/` o lo que da la búsqueda, las respuestas grabadas ya no valen y lo dicen: hay que pedir otras y leerlas otra vez. Con `--split test` y `--split more`, las otras dos hacen lo mismo con las 60 preguntas nuevas.

La revisión se mide igual:

```bash
python manage.py evaluate_review                       # las cifras de dev, con lo grabado
python manage.py evaluate_review --split test          # las de las frases nuevas
python manage.py evaluate_review --page pagina.html    # la página donde una persona marca las frases nuevas
python manage.py evaluate_review --marks marcas.txt --person 1    # guarda sus marcas, sin su nombre ni sus comentarios
python manage.py evaluate_review --split test --readers people    # las cifras contra lo que marcaron, y cuánto coinciden entre ellas
python manage.py evaluate_review --ask                 # pregunta al revisor lo que falte; gasta cuota de Groq
```

Para afinar al revisor se usa dev. Las frases de test dan una cifra limpia una sola vez: si se cambia el revisor después de verla, hacen falta respuestas a preguntas nuevas.

## Encender los vectores

Apagado por defecto. El modelo no puede ir dentro del servidor: con multilingual-e5-small el proceso pasaba de 222 a unos 690 MB, y el plan gratuito de Render tiene 512 (`users/search_eval/README.md`). Por eso los calcula Cloudflare Workers AI con [bge-m3](https://developers.cloudflare.com/workers-ai/models/bge-m3/), que tiene cuota gratuita: 10.000 neuronas al día y 1.075 por millón de tokens, unos 9 millones de tokens diarios (consultado el 2026-12-23). Pasada la cuota, en el plan gratuito da error y la búsqueda sigue solo por palabras.

1. Crear la cuenta y una clave con permiso para Workers AI.
2. Medir antes de encender, en local y con una base de pruebas: `python manage.py evaluate_knowledge --fetch --model bge-m3`. Guarda los vectores en `knowledge/eval/data/`, así que la medición se repite sin red.
3. Anotar aquí las cifras de dev y, una sola vez, las de test (`--test`). `MIN_COSINE` (`knowledge/retrieval.py`) se puede dejar vacío: entonces los vectores ayudan a ordenar y las palabras siguen decidiendo cuándo callar. Con e5-small esa fue la señal que aguantó en test, así que el coseno solo debería decidir con más preguntas que lo respalden.
4. Poner `CLOUDFLARE_ACCOUNT_ID` y `CLOUDFLARE_API_TOKEN` en Render. El arranque siguiente calcula los vectores de los pasajes.

La llamada real a Cloudflare no se ha probado: las pruebas simulan su respuesta con la forma de la API de OpenAI, que es la que Cloudflare dice seguir. El paso 2 lo comprueba antes de que llegue a producción.

Si Cloudflare falla, contestan las palabras y no se le vuelve a preguntar en 60 segundos.

## Repetir la medición de la búsqueda

Necesita un PostgreSQL con PostGIS y pgvector (`docker compose up db`). Carga las fuentes dentro de una transacción que se deshace, así que no cambia los pasajes de la tabla:

```bash
python manage.py evaluate_knowledge          # dev
python manage.py evaluate_knowledge --test   # dev y test
```

La CI la repite en cada pull request y deja las tablas en el resumen de la ejecución, y una prueba falla si las cifras se mueven de `knowledge/eval/baseline.json`.

Si cambia un texto de `corpus/` o una pregunta, los vectores guardados ya no valen y las pruebas lo dicen. Se rehacen con `python -m knowledge.eval.embed` (modelo y paquetes en `users/search_eval/README.md`).
