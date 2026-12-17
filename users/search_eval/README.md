# Evaluación de la búsqueda

Mide con cifras qué tan bien ordena el buscador de trabajadores (`users/services/recommendation_engine.py`), con un conjunto fijo de consultas y trabajadores ficticios. Sirve para comparar cualquier cambio del buscador (un arreglo, otro preprocesado, embeddings) siempre con la misma vara, en vez de a ojo.

## Qué hay aquí

| Fichero | Para qué sirve |
|---|---|
| `data/workers.json` | 46 trabajadores ficticios de Santa Marta en 11 oficios, con biografía, profesión, valoración y años de experiencia. |
| `data/queries.json` | 100 consultas en español de Colombia, escritas como las escribiría un cliente. |
| `dataset.py` | Carga los datos y aplica la regla de relevancia. |
| `metrics.py` | NDCG, MRR, precisión y recall de una consulta. |
| `runner.py` | Crea los trabajadores en la base de pruebas y pasa las consultas por el motor real. `rank_searches` acepta además filtros por búsqueda: lo usa la evaluación de punta a punta de «Cuéntame qué pasa» (`intake/eval/search.py`). |
| `report.py` | Promedios por partición, tablas e informe. |
| `baseline.json` | NDCG@5 de referencia por estrategia. |

Las pruebas están en `users/tests/`:

- `test_search_eval_metrics.py`: las métricas, con valores calculados a mano.
- `test_search_eval_dataset.py`: la integridad de los datos (oficios que existen, especialidades que algún trabajador tiene, consultas con al menos un trabajador relevante).
- `test_search_quality.py`: la medición. Necesita base de datos y falla si el NDCG@5 de una estrategia baja más de 0,01 de `baseline.json`.

## Los datos

Trabajadores y consultas son ficticios y se escribieron para este proyecto: no son personas ni búsquedas reales.

Trabajadores por oficio: plomería 7, electricidad 7, albañilería 7, pintura 6, carpintería 6, refrigeración 3, y 2 de cada uno de cerrajería, electrodomésticos, jardinería, herrería y vidriería. El motor solo lee la profesión y la biografía, y la base solo distingue cinco profesiones y «otro»: un cerrajero o un técnico de aires son `OTHER` para el motor.

Las consultas imitan cómo escribe un cliente: casi siempre describen el problema («se me tapó el lavaplatos», «se saltó el taco») y no el oficio. Seis son solo el oficio («plomero urgente», «electricista») y las nueve últimas llevan faltas de ortografía, tildes que faltan u oficios confundidos.

## Cómo se decide qué es relevante

Etiquetar a mano cada par de consulta y trabajador (100 × 46) no escala. Por eso cada lado lleva sus propias etiquetas:

- cada consulta dice qué oficio pide (`trade`), qué especialidades la resuelven (`skills`) y qué otros oficios también sirven si tienen una de esas especialidades (`also`);
- cada trabajador tiene un oficio y las especialidades que se leen en su biografía.

`dataset.grade` cruza las dos con la misma regla para todos los pares:

- **2, muy relevante:** el oficio pedido y una de las especialidades.
- **1, relevante:** el oficio pedido sin esas especialidades, u otro oficio de `also` con una de ellas.
- **0:** lo demás.

Ejemplo: «se me llueve la terraza» pide albañilería con impermeabilización o arreglo de goteras, y acepta pintura con impermeabilización. Un albañil que impermeabiliza vale 2, un albañil que solo pañeta y levanta muros vale 1 y un pintor que impermeabiliza fachadas vale 1.

## Métricas

Cada consulta pide 10 resultados, como el frontend (`src/api/recommendations.js` pide `Math.min(pageSize, 20)` con `pageSize` 10).

| Métrica | Qué mide |
|---|---|
| NDCG@5 | Calidad del orden de los 5 primeros, de 0 a 1. Cada resultado suma (2^relevancia - 1) / log2(posición + 1), y el total se divide por el del mejor orden posible. Premia poner arriba a los de relevancia 2. |
| MRR@10 | 1 / posición del primer resultado relevante (relevancia 1 o 2) entre los 10 primeros, o 0 si no hay ninguno. |
| P@5 | Parte de los 5 primeros puestos ocupada por un resultado relevante. Un puesto vacío cuenta como fallo. |
| Recall@10 | Parte de los trabajadores relevantes que aparece entre los 10 primeros. |
| Sin resultados | Porcentaje de consultas a las que el motor no devuelve nada. |

Todas son promedios sobre las consultas. Hay dos particiones: 60 consultas son `dev` y 40 son `test` (las de número acabado en 2, 4, 7 o 9). Al ajustar el buscador se mira `dev`; `test` solo se reporta, para no ajustar el buscador a las mismas consultas con las que se mide.

## Cómo se ejecuta

Las pruebas de métricas y de datos no usan base de datos:

```bash
python manage.py test users.tests.test_search_eval_metrics users.tests.test_search_eval_dataset
```

La medición necesita PostGIS, porque el motor lee los trabajadores de la base. Con la configuración de pruebas habitual del proyecto:

```bash
python manage.py test users.tests.test_search_quality
```

Para guardar además el informe (tablas en Markdown y, en un JSON al lado, el detalle por consulta: cada resultado con su relevancia y la puntuación que le dio el motor):

```bash
SEARCH_EVAL_REPORT=/ruta/informe.md python manage.py test users.tests.test_search_quality
```

`runner.py` se niega a ejecutarse si el nombre de la base no empieza por `test_`: los trabajadores ficticios solo se escriben en la base temporal que crea Django para las pruebas, nunca en una base real.

## Resultados

Medido el 9 de diciembre de 2026 sobre el commit `9eb8b52` (Python 3.13.2, scikit-learn 1.8.0), sin ubicación del cliente. Las mediciones anteriores son de antes de cuatro cambios: la del 4 de diciembre sobre `d282a49`, de antes de ordenar TF-IDF por similitud (punto 1 de «Lo que muestra la medición»), la del 7 de diciembre sobre `7ba0fd9`, de antes de comparar las formas de las palabras (punto 2), la del 7 de diciembre sobre `5f0b5b2`, de antes de corregir las faltas de ortografía (punto 3), y la del 7 de diciembre sobre `e092cbc`, de antes de reconocer el oficio por palabras enteras (punto 5). Esta última se repitió el 9 de diciembre sobre `b3cbcd4` y dio las mismas cifras.

Todas (100 consultas):

| Estrategia | NDCG@5 | MRR@10 | P@5 | Recall@10 | Sin resultados |
|---|---|---|---|---|---|
| tfidf | 0.720 | 0.925 | 0.476 | 0.612 | 0% |
| hybrid | 0.793 | 0.985 | 0.548 | 0.623 | 0% |
| fallback | 0.534 | 0.707 | 0.670 | 0.714 | 0% |

dev (60 consultas):

| Estrategia | NDCG@5 | MRR@10 | P@5 | Recall@10 | Sin resultados |
|---|---|---|---|---|---|
| tfidf | 0.697 | 0.895 | 0.440 | 0.596 | 0% |
| hybrid | 0.791 | 0.992 | 0.527 | 0.609 | 0% |
| fallback | 0.566 | 0.732 | 0.703 | 0.739 | 0% |

test (40 consultas):

| Estrategia | NDCG@5 | MRR@10 | P@5 | Recall@10 | Sin resultados |
|---|---|---|---|---|---|
| tfidf | 0.755 | 0.971 | 0.530 | 0.636 | 0% |
| hybrid | 0.795 | 0.975 | 0.580 | 0.643 | 0% |
| fallback | 0.487 | 0.670 | 0.620 | 0.676 | 0% |

El frontend usa `tfidf` cuando el cliente no comparte su ubicación y `hybrid` cuando sí. Sin ubicación, la proximidad vale 0 para todos, así que esta medición no cubre esa parte del híbrido.

## Lo que muestra la medición

1. **TF-IDF devolvía los resultados desordenados (ya está arreglado).** En la primera medición (4 de diciembre de 2026, sobre `d282a49`), en 57 de las 82 consultas con resultados la puntuación no bajaba de un puesto al siguiente: `_strategy_tfidf` elegía los 30 trabajadores más parecidos a la consulta, pero se quedaba con los 10 primeros en el orden en que los devolvía la base, no por similitud. El commit `90a54be` los ordena por similitud antes de recortar, y ya no sale ninguna consulta desordenada. Medidos los dos motores el 7 de diciembre, el NDCG@5 de tfidf sube de 0.456 a 0.466 (22 consultas mejoran, 22 empeoran y 56 quedan igual) y su MRR@10 baja de 0.653 a 0.638: el orden casi no cambia la calidad, porque lo flojo es la similitud (punto 2). El híbrido toma sus candidatos de ese mismo recorte, pero en estas 100 consultas devuelve las mismas listas antes y después del arreglo.
2. **El 18 % de las consultas no recibía nada; ahora todas reciben algo.** TF-IDF solo casaba palabras idénticas, y el cliente escribe en singular lo que las biografías dicen en plural: «nevera» y «neveras», «puerta» y «puertas», «chapa» y «chapas», «breaker» y «breakers». El commit `5f0b5b2` pasa cada palabra a singular y compara raíces (sección 4.4 de `docs/RECOMMENDATION_ARCHITECTURE.md`). Medido el 7 de diciembre, ninguna consulta se queda sin resultados y el NDCG@5 sube de 0.466 a 0.720 con tfidf (62 consultas mejoran y 11 empeoran) y de 0.488 a 0.738 con el híbrido. Siguen sin casar algunas formas del verbo («gotea» con «gotean» o «goteando») y los sinónimos que no están en la lista («cortar el pasto del patio» frente a «corte de césped» y «patios»). Las faltas de ortografía («electrisista») las trata el punto 3.
3. **Corregir las faltas casi no cambia estas consultas, que están bien escritas.** El commit `e092cbc` cambia cada palabra de la consulta que el índice no conoce por la conocida más parecida (sección 4.5 de `docs/RECOMMENDATION_ARCHITECTURE.md`, que lo mide metiendo una falta en cada consulta). Aquí cambia alguna palabra en 9 de las 100 consultas: 2 son faltas de verdad («electrisista», «urjente») y 7 son palabras bien escritas que ninguna biografía usa («seguido» → «segundo», «soldar» → «solar»). Medido el 7 de diciembre, 6 consultas cambian su lista con tfidf y con el híbrido, y el NDCG@5 se queda en 0.720 y 0.738. Con el híbrido, «electrisista para revisar las instalaciones» sube de 0.748 a 0.981 y «los bombillos titilan y se funden seguido» baja de 0.372 a 0.234. El fallback sube de 0.286 a 0.291, porque en la consulta de «electrisista» ya reconoce el oficio (de 0.248 a 0.811).
4. **El tope del vocabulario todavía no recorta, pero está cerca.** `max_features=1000` cuenta también los pares de palabras. Con las 46 biografías y el oficio que el motor añade a cada una («Plomero», «Electricista»...), el vocabulario tiene 951 términos (992 antes de comparar raíces; contados el 7 de diciembre), así que no deja nada fuera. Con unos pocos trabajadores más empezaría a descartar palabras.
5. **El fallback no lee la consulta cuando no reconoce el oficio, y ahora lo reconoce casi siempre.** Si `_detect_profession` no reconoce ninguno, devuelve los trabajadores mejor valorados de cualquier oficio: la misma lista para «cambiar la chapa de la puerta» que para «cortar el pasto del patio». Por eso nunca se queda sin resultados, pero tiene el NDCG@5 más bajo. Hasta `b3cbcd4` buscaba cuatro o cinco palabras por oficio como trozo de texto y acertaba el oficio en 49 de las 100 consultas. El commit `9eb8b52` compara palabras enteras con un vocabulario más amplio (sección 4.6 de `docs/RECOMMENDATION_ARCHITECTURE.md`) y acierta en 91. Medido el 9 de diciembre frente a `b3cbcd4`, el NDCG@5 del fallback sube de 0.291 a 0.534 (43 consultas mejoran y 2 empeoran) y el del híbrido, que suma 0.3 a los trabajadores del oficio detectado, de 0.738 a 0.793 (27 mejoran y 1 empeora: «soldar la bisagra del portón», de 0.920 a 0.651, porque la bisagra la lleva a carpintería). TF-IDF no usa el oficio y se queda en 0.720.

## Limitaciones

- Los datos son sintéticos y los escribió la misma persona que diseñó la regla de relevancia. Las cifras dicen si el buscador coincide con esas etiquetas, no si un cliente real queda satisfecho. Para eso están los clics y las contrataciones que la aplicación guarda en `RecommendationLog` (`worker_clicked`, `click_position`, `worker_hired`), descritos en la sección 6.2 de `docs/RECOMMENDATION_ARCHITECTURE.md`.
- 100 consultas y 46 trabajadores es poco: una diferencia de un par de centésimas entre dos versiones puede ser ruido.
- La regla no distingue entre dos trabajadores con la misma relevancia (por ejemplo, por valoración), así que no premia ni castiga ese orden.
- No mide la proximidad, porque las consultas no llevan ubicación.
- Solo hay consultas en español, aunque el motor también acepta inglés.

## Cómo subir la línea base

Cuando un cambio mejora las cifras:

1. Mide con `SEARCH_EVAL_REPORT` y compara las tablas con las de este README.
2. Actualiza `baseline.json` con los NDCG@5 nuevos redondeados a 3 decimales, la fecha, el commit y las versiones.
3. Actualiza la sección «Resultados» y explica la mejora en el PR.

Si cambian los datos (más consultas, otros trabajadores), las cifras dejan de ser comparables con las anteriores: hay que volver a medir la versión de antes con los datos nuevos.
