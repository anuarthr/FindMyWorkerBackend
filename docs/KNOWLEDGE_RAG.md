# Preguntas con fuentes (IA-13)

Una persona pregunta «¿cuánto dura la garantía de una reparación?» y recibe los pasajes que lo contestan, copiados de su fuente y con el enlace para comprobarlos. Si las fuentes no lo dicen, recibe «No lo encuentro en las fuentes».

Es la primera etapa de un RAG (buscar en fuentes antes de contestar): busca y copia. **Ningún modelo redacta nada**, así que no puede inventar una frase. Sí puede equivocarse de dos maneras, que están medidas abajo: traer un pasaje que no contesta, o contestar cuando debía callar. La segunda etapa, en otro PR, redactará una respuesta con citas a partir de estos pasajes.

Es información general y no asesoría legal, y cada respuesta lo dice.

## Resultados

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

El artículo 41 de la Ley 23 de 1982 permite reproducir las normas si se respeta la edición oficial (cita en el [README](../README.md)).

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

Solo lee, pero es un POST para que la pregunta no quede en la dirección ni, con ella, en los registros de acceso. La pregunta no se guarda, y antes de buscar o de mandarla fuera se le quitan correos, enlaces, teléfonos, direcciones y números de documento (`intake.privacy.redact`). Los nombres de personas no se detectan.

Los enlaces de los textos de FindMyWorker llevan al fichero en la rama `master` de GitHub: funcionan desde que se mergee este cambio.

## Encender los vectores

Apagado por defecto. El modelo no puede ir dentro del servidor: con multilingual-e5-small el proceso pasaba de 222 a unos 690 MB, y el plan gratuito de Render tiene 512 (`users/search_eval/README.md`). Por eso los calcula Cloudflare Workers AI con [bge-m3](https://developers.cloudflare.com/workers-ai/models/bge-m3/), que tiene cuota gratuita: 10.000 neuronas al día y 1.075 por millón de tokens, unos 9 millones de tokens diarios (consultado el 2026-12-23). Pasada la cuota, en el plan gratuito da error y la búsqueda sigue solo por palabras.

1. Crear la cuenta y una clave con permiso para Workers AI.
2. Medir antes de encender, en local y con una base de pruebas: `python manage.py evaluate_knowledge --fetch --model bge-m3`. Guarda los vectores en `knowledge/eval/data/`, así que la medición se repite sin red.
3. Anotar aquí las cifras de dev y, una sola vez, las de test (`--test`). `MIN_COSINE` (`knowledge/retrieval.py`) se puede dejar vacío: entonces los vectores ayudan a ordenar y las palabras siguen decidiendo cuándo callar. Con e5-small esa fue la señal que aguantó en test, así que el coseno solo debería decidir con más preguntas que lo respalden.
4. Poner `CLOUDFLARE_ACCOUNT_ID` y `CLOUDFLARE_API_TOKEN` en Render. El arranque siguiente calcula los vectores de los pasajes.

La llamada real a Cloudflare no se ha probado: las pruebas simulan su respuesta con la forma de la API de OpenAI, que es la que Cloudflare dice seguir. El paso 2 lo comprueba antes de que llegue a producción.

Si Cloudflare falla, contestan las palabras y no se le vuelve a preguntar en 60 segundos.

## Repetir la medición

Necesita un PostgreSQL con PostGIS y pgvector (`docker compose up db`). Carga las fuentes dentro de una transacción que se deshace, así que no cambia los pasajes de la tabla:

```bash
python manage.py evaluate_knowledge          # dev
python manage.py evaluate_knowledge --test   # dev y test
```

La CI la repite en cada pull request y deja las tablas en el resumen de la ejecución, y una prueba falla si las cifras se mueven de `knowledge/eval/baseline.json`.

Si cambia un texto de `corpus/` o una pregunta, los vectores guardados ya no valen y las pruebas lo dicen. Se rehacen con `python -m knowledge.eval.embed` (modelo y paquetes en `users/search_eval/README.md`).
