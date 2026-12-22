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
| `offline.py` | El mismo motor con los trabajadores en memoria: da las listas `tfidf` e `hybrid` sin base de datos. |
| `vectors.py` y `compare.py` | La búsqueda por vectores frente a las listas del motor (sección «Búsqueda por vectores»). |
| `data/vectors.json` | Los vectores de los 46 trabajadores y las 100 consultas, con el modelo y la fecha. |
| `vectors_baseline.json` | NDCG@5 de referencia de las listas de `compare.py`. |
| `embed.py`, `embed_cost.py` y `requirements-embed.txt` | Calculan los vectores y miden lo que cuesta. Son los únicos que necesitan el modelo, en un entorno aparte. |

Las pruebas están en `users/tests/`:

- `test_search_eval_metrics.py`: las métricas, con valores calculados a mano.
- `test_search_eval_dataset.py`: la integridad de los datos (oficios que existen, especialidades que algún trabajador tiene, consultas con al menos un trabajador relevante).
- `test_search_quality.py`: la medición. Necesita base de datos y falla si el NDCG@5 de una estrategia baja más de 0,01 de `baseline.json`.
- `test_search_vectors.py`: la comparación con los vectores y quién compite en el híbrido, sin base de datos.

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

Medido con PostGIS el 22 de diciembre de 2026 sobre el commit `46aaa08` (Python 3.13.2, scikit-learn 1.8.0), sin ubicación del cliente. Las mediciones anteriores son de antes de cinco cambios: la del 4 de diciembre sobre `d282a49`, de antes de ordenar TF-IDF por similitud (punto 1 de «Lo que muestra la medición»), la del 7 de diciembre sobre `7ba0fd9`, de antes de comparar las formas de las palabras (punto 2), la del 7 de diciembre sobre `5f0b5b2`, de antes de corregir las faltas de ortografía (punto 3), la del 7 de diciembre sobre `e092cbc`, de antes de reconocer el oficio por palabras enteras (punto 5; repetida el 9 de diciembre sobre `b3cbcd4`, con las mismas cifras), y la del 9 de diciembre sobre `9eb8b52`, de antes de que el híbrido puntúe a todos los trabajadores del oficio (punto 6).

Todas (100 consultas):

| Estrategia | NDCG@5 | MRR@10 | P@5 | Recall@10 | Sin resultados |
|---|---|---|---|---|---|
| tfidf | 0.720 | 0.925 | 0.476 | 0.612 | 0% |
| hybrid | 0.895 | 0.981 | 0.786 | 0.911 | 0% |
| fallback | 0.534 | 0.707 | 0.670 | 0.714 | 0% |

dev (60 consultas):

| Estrategia | NDCG@5 | MRR@10 | P@5 | Recall@10 | Sin resultados |
|---|---|---|---|---|---|
| tfidf | 0.697 | 0.895 | 0.440 | 0.596 | 0% |
| hybrid | 0.917 | 0.992 | 0.800 | 0.930 | 0% |
| fallback | 0.566 | 0.732 | 0.703 | 0.739 | 0% |

test (40 consultas):

| Estrategia | NDCG@5 | MRR@10 | P@5 | Recall@10 | Sin resultados |
|---|---|---|---|---|---|
| tfidf | 0.755 | 0.971 | 0.530 | 0.636 | 0% |
| hybrid | 0.861 | 0.966 | 0.765 | 0.883 | 0% |
| fallback | 0.487 | 0.670 | 0.620 | 0.676 | 0% |

El frontend pide siempre `hybrid`, con ubicación o sin ella. Hasta el 22 de diciembre de 2026 (su PR 34) pedía `tfidf` cuando el cliente no compartía su ubicación, y cambió por esta medición: en `test`, el NDCG@5 pasa de 0.755 con tfidf a 0.861 con el híbrido (+0.107, de +0.027 a +0.179 con el intervalo del 95 % de «Búsqueda por vectores»; mejoran 21 consultas y empeoran 7). Sin ubicación, la proximidad vale 0 para todos, así que esta medición no cubre esa parte del híbrido.

## Lo que muestra la medición

1. **TF-IDF devolvía los resultados desordenados (ya está arreglado).** En la primera medición (4 de diciembre de 2026, sobre `d282a49`), en 57 de las 82 consultas con resultados la puntuación no bajaba de un puesto al siguiente: `_strategy_tfidf` elegía los 30 trabajadores más parecidos a la consulta, pero se quedaba con los 10 primeros en el orden en que los devolvía la base, no por similitud. El commit `90a54be` los ordena por similitud antes de recortar, y ya no sale ninguna consulta desordenada. Medidos los dos motores el 7 de diciembre, el NDCG@5 de tfidf sube de 0.456 a 0.466 (22 consultas mejoran, 22 empeoran y 56 quedan igual) y su MRR@10 baja de 0.653 a 0.638: el orden casi no cambia la calidad, porque lo flojo es la similitud (punto 2). El híbrido toma sus candidatos de ese mismo recorte, pero en estas 100 consultas devuelve las mismas listas antes y después del arreglo.
2. **El 18 % de las consultas no recibía nada; ahora todas reciben algo.** TF-IDF solo casaba palabras idénticas, y el cliente escribe en singular lo que las biografías dicen en plural: «nevera» y «neveras», «puerta» y «puertas», «chapa» y «chapas», «breaker» y «breakers». El commit `5f0b5b2` pasa cada palabra a singular y compara raíces (sección 4.4 de `docs/RECOMMENDATION_ARCHITECTURE.md`). Medido el 7 de diciembre, ninguna consulta se queda sin resultados y el NDCG@5 sube de 0.466 a 0.720 con tfidf (62 consultas mejoran y 11 empeoran) y de 0.488 a 0.738 con el híbrido. Siguen sin casar algunas formas del verbo («gotea» con «gotean» o «goteando») y los sinónimos que no están en la lista («cortar el pasto del patio» frente a «corte de césped» y «patios»). Las faltas de ortografía («electrisista») las trata el punto 3.
3. **Corregir las faltas casi no cambia estas consultas, que están bien escritas.** El commit `e092cbc` cambia cada palabra de la consulta que el índice no conoce por la conocida más parecida (sección 4.5 de `docs/RECOMMENDATION_ARCHITECTURE.md`, que lo mide metiendo una falta en cada consulta). Aquí cambia alguna palabra en 9 de las 100 consultas: 2 son faltas de verdad («electrisista», «urjente») y 7 son palabras bien escritas que ninguna biografía usa («seguido» → «segundo», «soldar» → «solar»). Medido el 7 de diciembre, 6 consultas cambian su lista con tfidf y con el híbrido, y el NDCG@5 se queda en 0.720 y 0.738. Con el híbrido, «electrisista para revisar las instalaciones» sube de 0.748 a 0.981 y «los bombillos titilan y se funden seguido» baja de 0.372 a 0.234. El fallback sube de 0.286 a 0.291, porque en la consulta de «electrisista» ya reconoce el oficio (de 0.248 a 0.811).
4. **El tope del vocabulario todavía no recorta, pero está cerca.** `max_features=1000` cuenta también los pares de palabras. Con las 46 biografías y el oficio que el motor añade a cada una («Plomero», «Electricista»...), el vocabulario tiene 951 términos (992 antes de comparar raíces; contados el 7 de diciembre), así que no deja nada fuera. Con unos pocos trabajadores más empezaría a descartar palabras.
5. **El fallback no lee la consulta cuando no reconoce el oficio, y ahora lo reconoce casi siempre.** Si `_detect_profession` no reconoce ninguno, devuelve los trabajadores mejor valorados de cualquier oficio: la misma lista para «cambiar la chapa de la puerta» que para «cortar el pasto del patio». Por eso nunca se queda sin resultados, pero tiene el NDCG@5 más bajo. Hasta `b3cbcd4` buscaba cuatro o cinco palabras por oficio como trozo de texto y acertaba el oficio en 49 de las 100 consultas. El commit `9eb8b52` compara palabras enteras con un vocabulario más amplio (sección 4.6 de `docs/RECOMMENDATION_ARCHITECTURE.md`) y acierta en 91. Medido el 9 de diciembre frente a `b3cbcd4`, el NDCG@5 del fallback sube de 0.291 a 0.534 (43 consultas mejoran y 2 empeoran) y el del híbrido, que suma 0.3 a los trabajadores del oficio detectado, de 0.738 a 0.793 (27 mejoran y 1 empeora: «soldar la bisagra del portón», de 0.920 a 0.651, porque la bisagra la lleva a carpintería). TF-IDF no usa el oficio y se queda en 0.720.
6. **Al híbrido le faltaban candidatos (ya está arreglado).** Los tomaba de TF-IDF, que solo encuentra a quien comparte alguna palabra con la consulta: con «el breaker se baja a cada rato», a uno de los siete electricistas. El commit `46aaa08` hace competir también a los demás trabajadores del oficio que pide la consulta, cada uno con su similitud (0 si no comparte ninguna palabra). Medido el 22 de diciembre, frente al motor sin ese cambio:

   | Híbrido | NDCG@5 | MRR@10 | P@5 | Recall@10 | Mejoran y empeoran |
   |---|---|---|---|---|---|
   | dev (60) | 0.791 → 0.917 | 0.992 → 0.992 | 0.527 → 0.800 | 0.609 → 0.930 | 27 y 2 |
   | test (40) | 0.795 → 0.861 | 0.975 → 0.966 | 0.580 → 0.765 | 0.643 → 0.883 | 14 y 1 |

   El NDCG@5 sube de media 0.125 en `dev` (de +0.081 a +0.170) y 0.067 en `test` (de +0.009 a +0.120), con el intervalo del 95 % de «Búsqueda por vectores». La cifra que vale es la de `test`, porque las palabras con las que se detecta el oficio se ajustaron con `dev`. Las 32 consultas en las que no se detecta un oficio reciben la misma lista que antes. Las que reciben menos de cinco trabajadores bajan de 25 a 10, y ninguna de esas 10 tiene un oficio detectado. Lo notan las búsquedas que usan el híbrido: todas las del servidor MCP y todas las de la web (hasta el PR 34 del frontend, solo cuando el cliente compartía su ubicación).

   **El riesgo es leer mal el oficio, porque la lista se llena de ese oficio.** Pasa en 2 de las 100 consultas. «soldar la bisagra del portón» (`test`) se lee como carpintería: los dos herreros bajan de los puestos 2 y 4 al 7 y al 9, y el NDCG@5, de 0.651 a 0. «voy a remodelar el baño y hay que mover los puntos de agua» (`dev`) se lee como albañilería y baja de 0.512 a 0.161. La tercera que empeora lee bien el oficio: en «se está saliendo el agua por debajo del sanitario» (`dev`, de 0.989 a 0.893), un plomero sin palabras en común pero mejor valorado se pone por delante de uno que sí hace ese trabajo.

## Búsqueda por vectores

TF-IDF compara palabras: el trabajador que no comparte ninguna con la consulta no sale. Un modelo de *embeddings* convierte cada texto en un vector (aquí, una lista de 384 números), de forma que los textos de significado parecido queden cerca aunque usen otras palabras. Esta sección mide si ordenar por esa cercanía da mejores listas. Es solo una medición: la aplicación no usa vectores.

**Respuesta corta:** no. En `test` los vectores ordenan peor que el híbrido, y sumarlos a las listas del motor no da ninguna mejora que se distinga del ruido. Lo que sí mejora el híbrido no necesita vectores: dejar entrar a todos los trabajadores del oficio que pide la consulta. El motor ya lo hace (punto 6 de «Lo que muestra la medición»).

### Qué se compara

| Lista | Cómo ordena |
|---|---|
| tfidf, hybrid | Las del motor. `offline.py` las repite sin base de datos y da las mismas cifras que «Resultados». |
| vectors | Por el coseno entre el vector de la consulta y el de cada trabajador. |
| tfidf+vectors, hybrid+vectors | Las dos listas unidas por sus puestos (*reciprocal rank fusion*): cada trabajador suma 1 / (60 + puesto) por cada lista en la que sale. |
| hybrid+trade | Los trabajadores que encuentra TF-IDF y todos los del oficio detectado, con la puntuación del híbrido. No usa vectores: es el control que separa lo que aporta el modelo de lo que aporta tener más candidatos. Desde el commit `46aaa08` es lo que hace el motor. |
| hybrid+trade+vectors | La anterior, con los 20 más cercanos por vector también dentro y la media de las dos similitudes (cada una llevada a una escala de 0 a 1) en vez de solo la de TF-IDF. |

El modelo es `multilingual-e5-small` en la versión ONNX de 8 bits de `Xenova/multilingual-e5-small`, sobre CPU. Como pide su ficha, los textos llevan delante `query: ` o `passage: `, el vector de un texto es la media de los de sus *tokens* (los trozos en que lo parte el modelo) y se escala a longitud 1. De cada trabajador se usa el texto que indexa el motor, la biografía y el oficio; de cada consulta, lo que escribió la persona.

Todo lo que había que elegir se eligió con `dev`:

- el texto del trabajador: con el oficio, el NDCG@5 de vectors es 0.712; solo con la biografía, 0.680;
- la constante de la fusión, entre 1 y 60, y cuántos trabajadores pone cada lista, entre 10 y los 46: casi no cambian nada (tfidf+vectors va de 0.751 a 0.758).

El commit `6a641b2` dejó fijadas la configuración y las seis comparaciones de abajo antes de mirar `test`, que se midió una sola vez.

### Resultados de la comparación

Medido el 21 de diciembre de 2026 sobre el commit `6a641b2` (Python 3.13.2, scikit-learn 1.8.0, numpy 2.4.1). Ninguna lista deja una consulta sin resultados.

El híbrido de estas tablas es el de entonces, que solo puntuaba a quien le pasaba TF-IDF. Repetida el 22 de diciembre sobre `46aaa08`, hybrid da las cifras de hybrid+trade y las demás listas no cambian, salvo hybrid+vectors: sube a 0.871 en `dev` y a 0.822 en `test`. Los vectores tampoco ayudan a ese híbrido. Unirlos a su lista le resta 0.046 en `dev` (de -0.087 a -0.002) y 0.040 en `test` (de -0.085 a +0.011, dentro del ruido), y los vectores solos quedan a -0.163 en `test` (de -0.248 a -0.073).

dev (60 consultas):

| Lista | NDCG@5 | MRR@10 | P@5 | Recall@10 |
|---|---|---|---|---|
| tfidf | 0.697 | 0.895 | 0.440 | 0.596 |
| hybrid | 0.791 | 0.992 | 0.527 | 0.609 |
| vectors | 0.712 | 0.881 | 0.490 | 0.639 |
| tfidf+vectors | 0.758 | 0.926 | 0.507 | 0.675 |
| hybrid+vectors | 0.792 | 0.954 | 0.540 | 0.677 |
| hybrid+trade | 0.917 | 0.992 | 0.800 | 0.930 |
| hybrid+trade+vectors | 0.930 | 0.983 | 0.803 | 0.939 |

test (40 consultas):

| Lista | NDCG@5 | MRR@10 | P@5 | Recall@10 |
|---|---|---|---|---|
| tfidf | 0.755 | 0.971 | 0.530 | 0.636 |
| hybrid | 0.795 | 0.975 | 0.580 | 0.643 |
| vectors | 0.698 | 0.905 | 0.475 | 0.608 |
| tfidf+vectors | 0.762 | 0.983 | 0.520 | 0.672 |
| hybrid+vectors | 0.780 | 0.975 | 0.545 | 0.690 |
| hybrid+trade | 0.861 | 0.966 | 0.765 | 0.883 |
| hybrid+trade+vectors | 0.865 | 0.958 | 0.750 | 0.890 |

Diferencia media de NDCG@5 entre dos listas, consulta por consulta, con su intervalo del 95 % (10.000 remuestreos). Si el intervalo contiene el 0, la diferencia puede ser ruido.

| Comparación | dev | test | En test mejoran y empeoran |
|---|---|---|---|
| vectors frente a tfidf | +0.015 (de -0.045 a +0.077) | -0.056 (de -0.120 a +0.001) | 14 y 14 |
| vectors frente a hybrid | -0.079 (de -0.141 a -0.018) | **-0.096 (de -0.163 a -0.039)** | 8 y 21 |
| tfidf+vectors frente a tfidf | +0.061 (de +0.026 a +0.099) | +0.008 (de -0.028 a +0.044) | 13 y 9 |
| hybrid+vectors frente a hybrid | +0.001 (de -0.036 a +0.040) | -0.015 (de -0.041 a +0.007) | 12 y 11 |
| hybrid+trade frente a hybrid | +0.125 (de +0.081 a +0.170) | **+0.067 (de +0.009 a +0.120)** | 14 y 1 |
| hybrid+trade+vectors frente a hybrid+trade | +0.013 (de -0.015 a +0.041) | +0.004 (de -0.023 a +0.031) | 13 y 5 |

En negrita, las dos que en `test` se salen del ruido.

### Lo que muestra la comparación

1. **Los vectores solos ordenan peor que el híbrido y no mejor que TF-IDF.** Captan el tema y fallan el oficio. Con «el aire está goteando agua dentro del cuarto» ponen a tres plomeros y a un técnico de lavadoras por delante del de aires (de 0.851 con el híbrido a 0.215); con «hacer una reja para la ventana», a dos vidrieros (de 0.945 a 0.119); con «instalar cámaras de seguridad en el negocio», a un cerrajero que repara cajas fuertes (de 1.000 a 0.571). Tampoco conocen todos los sinónimos: con «necesito un fontanero», que el motor resuelve con su lista, el primero es un albañil (de 1.000 a 0.214). Aciertan en algunas que el motor no resuelve: «voy a remodelar el baño y hay que mover los puntos de agua» sube de 0.512 a 0.936 y «levantar un muro en bloque en el patio», de 0.606 a 1.000.
2. **Unir las listas prometía en `dev` y no se repitió en `test`.** tfidf+vectors ganaba 0.061 en `dev`, fuera del ruido, y en `test` se queda en 0.008, dentro. Con el híbrido no mejora en ninguna de las dos. Lo que sube es el Recall@10 (con el híbrido, de 0.643 a 0.690 en `test`), pero hybrid+trade lo lleva a 0.883 sin modelo.
3. **Al híbrido le faltaban candidatos, no una similitud mejor.** Solo puntuaba a los 20 trabajadores que le pasa TF-IDF. Cuando detectaba el oficio que pide la consulta, entre ellos estaba apenas la mitad de los de ese oficio (144 de 286 en `dev`, 96 de 168 en `test`): los demás no comparten ninguna palabra con ella (menos uno, en `dev`, que se quedaba fuera de esos 20) y no salían. Con «el breaker se baja a cada rato» devolvía un trabajador, y hay siete electricistas; en total, 25 de las 100 consultas recibían menos de cinco. Dejarlos entrar a todos lleva la P@5 de `test` de 0.580 a 0.765, sin modelo ni más memoria. El riesgo es leer mal el oficio: «soldar la bisagra del portón», que el motor lee como carpintería, se llena de carpinteros y baja de 0.651 a 0. Es la única consulta de `test` que empeora. El commit `46aaa08` lo llevó al motor (punto 6 de «Lo que muestra la medición»).

### Lo que costaría en producción

Los vectores de los trabajadores se pueden calcular una vez y guardar. El de la consulta, no: hay que calcularlo en cada búsqueda, con el modelo cargado en memoria. Medido el 21 de diciembre de 2026 en un PC (Ryzen 5 5500, WSL2) con un hilo; en Render no se ha medido nada.

| | Memoria | Pico al cargar |
|---|---|---|
| Proceso del backend (daphne, sin base de datos) con el índice de TF-IDF | 222 MB | |
| El mismo, con el modelo y su tokenizador | unos 690 MB | unos 780 MB |
| Lo que da el plan gratuito de Render | 512 MB | 512 MB |

- **No cabe.** El plan gratuito da 512 MB y 0,1 CPU ([planes de Render](https://render.com/docs/compute-plans), leído el 21 de diciembre de 2026).
- **Lo que más pesa es el tokenizador**, la pieza que parte el texto y busca cada trozo en un vocabulario de 250.000: unos 350 MB, frente a unos 110 del modelo. Con uno mínimo, escrito para esta medición y que da los mismos tokens en los 338 textos probados, el conjunto baja a 444 MB con un pico de 511 (ya con el cliente de S3, que suma 20). Es justo el límite, sin margen para la base de datos ni para varias peticiones a la vez.
- **El tiempo no es el problema.** Son 5 ms de CPU por búsqueda, y las listas del motor cuestan menos de 1. Con la décima parte de una CPU, imitada parando el proceso 90 de cada 100 ms, son unos 100 ms por búsqueda y entre 23 y 28 s más en cada arranque.
- **En el navegador** no gastaría memoria del servidor, pero cada cliente tendría que descargar unos 135 MB antes de su primera búsqueda.

### Cómo se repite la comparación

```bash
python manage.py evaluate_search_vectors                        # dev
python manage.py evaluate_search_vectors --split all            # dev y test
python manage.py evaluate_search_vectors --pair vectors hybrid  # además, las consultas que más cambian
```

No usa la base de datos, el modelo ni la red: lee `data/vectors.json`. `test_search_vectors.py` la repite en el CI y falla si el NDCG@5 de una lista baja más de 0,01 de `vectors_baseline.json`, si el motor en memoria se aparta de las cifras medidas con PostGIS o si una biografía o una consulta cambia sin volver a calcular su vector.

Para calcular los vectores otra vez hacen falta el modelo (135 MB) y un entorno aparte, porque la aplicación no usa esos paquetes:

1. Descarga `onnx/model_int8.onnx` y `tokenizer.json` de la [revisión `761b726` de Xenova/multilingual-e5-small](https://huggingface.co/Xenova/multilingual-e5-small/tree/761b726dd34fb83930e26aab4e9ac3899aa1fa78) y déjalos juntos en una carpeta. `embed.py` comprueba que son esos mismos ficheros.
2. Crea el entorno e instala `users/search_eval/requirements-embed.txt`.
3. Desde la raíz del repositorio, con ese entorno:

```bash
python -m users.search_eval.embed /ruta/del/modelo       # escribe data/vectors.json
python -m users.search_eval.embed_cost /ruta/del/modelo  # memoria y tiempo del modelo, solo en Linux
```

### Límites de la comparación

- Es un solo modelo, pequeño y en 8 bits. No se han probado su versión completa ni otros mayores, que podrían ordenar mejor y ocuparían más.
- Las listas de palabras con las que el motor detecta el oficio se ajustaron con `dev`, así que hybrid+trade sale ahí mejor de lo que es. La cifra que vale es la de `test`.
- Son seis comparaciones con 40 consultas. Con un intervalo del 95 % en cada una, alguna puede salirse del 0 por azar, y el de hybrid+trade empieza en +0.009.
- `test` ya está leída para estas listas. Un cambio pensado a partir de esas consultas necesita otras nuevas para comprobarse.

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
4. Repite `evaluate_search_vectors --split all` y actualiza `vectors_baseline.json`: esa comparación parte de las mismas listas. Si cambió `_strategy_tfidf`, `_workers_of_profession` o la fórmula del híbrido, llévalo antes a `offline.py`.

Si cambian los datos (más consultas, otros trabajadores), las cifras dejan de ser comparables con las anteriores: hay que volver a medir la versión de antes con los datos nuevos.
