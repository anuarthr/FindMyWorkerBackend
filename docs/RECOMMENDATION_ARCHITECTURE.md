# Sistema de Recomendación Semántica Multiidioma - FindMyWorker

## Arquitectura y Decisiones Técnicas

**Autor:** FindMyWorker Team  
**Fecha:** Enero 2026  
**Versión:** 2.0 (Multiidioma)

---

## 📋 Tabla de Contenidos

- [1. Resumen Ejecutivo](#1-resumen-ejecutivo)
- [2. Soporte Multiidioma](#2--soporte-multiidioma)
- [3. Decisiones Arquitectónicas](#3-decisiones-arquitectónicas)
- [3. Fundamentos Teóricos](#3-fundamentos-teóricos)
- [4. Implementación Técnica](#4-implementación-técnica)
- [5. Estrategias de Ranking](#5-estrategias-de-ranking)
- [6. Evaluación y Métricas](#6-evaluación-y-métricas)
- [7. Optimizaciones de Performance](#7-optimizaciones-de-performance)
- [8. Trabajo Futuro](#8-trabajo-futuro)
- [9. Referencias](#9-referencias)

---

## 1. Resumen Ejecutivo

FindMyWorker implementa un sistema de recomendación semántica **multiidioma** basado en **TF-IDF (Term Frequency-Inverse Document Frequency)** para conectar clientes con trabajadores de servicios mediante búsqueda en lenguaje natural.

### Características Principales

- ✅ **Búsqueda Semántica Multiidioma**: Soporta inglés y español automáticamente
- ✅ **Búsqueda en Lenguaje Natural**: 
  - 🇪🇸 _"plomero urgente para reparar fuga"_
  - 🇬🇧 _"need plumber to fix urgent leak"_
- ✅ **3 Estrategias de Ranking**: TF-IDF puro, Fallback geo-rating, Híbrido combinado
- ✅ **Explicabilidad (XAI)**: Cada recomendación incluye justificación de por qué se sugirió
- ✅ **Tolera faltas de ortografía**: «electrisista» encuentra electricistas y la respuesta dice qué se corrigió (§4.5)
- ✅ **A/B Testing**: Framework para comparar efectividad de diferentes estrategias
- ✅ **Production-Ready**: Caching, rate limiting, logging, métricas

---

## 2. 🌍 Soporte Multiidioma

### 2.1 Idiomas Soportados

- 🇪🇸 **Español**: Stopwords + 65+ sinónimos
- 🇬🇧 **Inglés**: Stopwords + 75+ sinónimos

### 2.2 Detección Automática

El sistema procesa búsquedas en ambos idiomas **automáticamente** sin configuración:

```python
# Funciona con español
GET /api/users/workers/recommend/?query=necesito+electricista+urgente

# Funciona con inglés  
GET /api/users/workers/recommend/?query=need+electrician+asap

# Funciona con búsquedas mixtas
GET /api/users/workers/recommend/?query=plumber+urgente+leak
```

### 2.3 Expansión de Sinónimos Bilingüe

**Español:**
- `plomero` → fontanero, gasfiter, tubero, plomería
- `urgente` → emergencia, rápido, inmediato

**Inglés:**
- `plumber` → plumbing, pipes, drainage, waterworks
- `urgent` → emergency, asap, immediate, quick

---

## 3. Decisiones Arquitectónicas

### 2.1 ¿Por qué TF-IDF y no Embeddings (Word2Vec/BERT)?

**Decisión:** Usar TF-IDF con n-gramas (1,2). Los embeddings, vectores que acercan los textos de significado parecido aunque no compartan palabras, se han medido y no ordenan mejor.

**Qué se midió:** el 21 de diciembre de 2026, sobre el commit `6a641b2`, las 100 consultas y los 46 trabajadores ficticios de `users/search_eval`, con el modelo `multilingual-e5-small` en su versión de 8 bits. La configuración se eligió con las 60 consultas de desarrollo; las 40 de prueba se miraron una sola vez, al final.

| NDCG@5 | Desarrollo | Prueba |
|--------|------------|--------|
| TF-IDF | 0.697 | 0.755 |
| Híbrido de entonces | 0.791 | 0.795 |
| Embeddings solos | 0.712 | 0.698 |
| TF-IDF y embeddings, listas unidas por puestos | 0.758 | 0.762 |
| Híbrido y embeddings, listas unidas por puestos | 0.792 | 0.780 |
| Híbrido con todos los trabajadores del oficio detectado, sin embeddings (el de ahora) | 0.917 | 0.861 |

**Qué dicen las consultas de prueba** (diferencia media de NDCG@5 e intervalo del 95 %):

- Los embeddings solos ordenan peor que el híbrido: -0.096 (de -0.163 a -0.039). Frente a TF-IDF tampoco mejoran: -0.056 (de -0.120 a +0.001).
- Unirlos a las listas del motor no se distingue del ruido: +0.008 con TF-IDF (de -0.028 a +0.044) y -0.015 con el híbrido (de -0.041 a +0.007).
- Lo que sí mejora el híbrido no usa embeddings: puntuar a todos los trabajadores del oficio que pide la consulta, y no solo a los que comparten alguna palabra con ella. Da +0.067 (de +0.009 a +0.120), y el motor lo hace desde el commit `46aaa08` (§5.1).
- Frente al híbrido de ahora (medido el 22 de diciembre de 2026 sobre `46aaa08`), los embeddings solos quedan más lejos, -0.163 (de -0.248 a -0.073), y unirlos a su lista sigue sin mejorarla: -0.040 (de -0.085 a +0.011).

**Qué costarían** (medido el mismo día en un PC con un hilo, no en Render):

| Criterio | TF-IDF | Embeddings |
|----------|--------|------------|
| **Memoria del proceso del backend** | 222 MB | Unos 690 MB; el plan gratuito de Render da 512 MB |
| **CPU por búsqueda** | 0.7 ms | 5.3 ms, solo para el vector de la consulta |
| **Explicación de cada resultado** | Las palabras en común y su peso | Un número, sin palabras que enseñar |

**Cuándo volver a medirlo:** con consultas de clientes reales, con muchos más trabajadores o con un servidor que tenga más memoria. Las consultas leídas una por una, los límites de la medición y cómo repetirla están en `users/search_eval/README.md`, en «Búsqueda por vectores».

### 2.2 Estrategias Híbridas vs. Pure ML

**Decisión:** Implementar 3 estrategias comparables via A/B testing.

**Estrategia A - TF-IDF Puro:**
```python
score = cosine_similarity(query_vector, worker_bio_vector)
```

**Estrategia B - Fallback (Sin ML):**
```python
score = (rating_normalized + proximity_bonus) / 2
```

**Estrategia C - Híbrido:**
```python
score = 0.5 * tfidf_score + 0.3 * rating_normalized + 0.2 * proximity_normalized
```

**Justificación:**
- **A** demuestra capacidad ML pura
- **B** es fallback robusto si ML falla
- **C** combina señales múltiples (común en producción)

Los pesos de C fueron determinados empíricamente priorizando relevancia semántica.

---

## 3. Fundamentos Teóricos

### 3.1 TF-IDF (Term Frequency-Inverse Document Frequency)

**Fórmula:**

```
TF-IDF(t, d, D) = TF(t, d) × IDF(t, D)

Donde:
  TF(t, d) = frecuencia del término t en documento d
  IDF(t, D) = log(N / df(t))
  N = total de documentos
  df(t) = documentos que contienen t
```

**Intuición:** Términos frecuentes en un documento pero raros en el corpus son más distintivos.

**Ejemplo:**

| Término | TF (bio plomero) | IDF (corpus) | TF-IDF |
|---------|------------------|--------------|---------|
| plomero | 3 | 2.5 | 7.5 |
| experiencia | 1 | 0.5 | 0.5 |
| el | 5 | 0.1 | 0.5 |

### 3.2 Similitud del Coseno

**Fórmula:**

```
cosine_similarity(A, B) = (A · B) / (||A|| × ||B||)

Rango: [0, 1]
  0 = vectores ortogonales (sin similitud)
  1 = vectores idénticos (máxima similitud)
```

**Ventaja:** Invariante a la longitud del documento (normaliza por magnitud).

---

## 4. Implementación Técnica

### 4.1 Pipeline de Procesamiento

```
Query del Usuario
    ↓
[1. Preprocesamiento]
    - Corrección de faltas de ortografía (electrisista → electricista)
    - Lowercasing
    - Remoción de puntuación
    - Expansión de sinónimos
    - Remoción de stopwords
    - Singular de cada palabra (neveras → nevera)
    ↓
[2. Vectorización TF-IDF]
    - Raíz de cada palabra, sin tildes (instalación → instal)
    - Transformar a vector numérico
    - Aplicar pesos TF-IDF
    ↓
[3. Similitud del Coseno]
    - Comparar con vectores de trabajadores
    - Calcular scores
    ↓
[4. Ranking & Filtros]
    - Aplicar filtros (geo, rating)
    - Ordenar por score
    - Top-N resultados
    ↓
[5. Explicabilidad]
    - Extraer keywords matched
    - Generar justificación
    ↓
Resultados + Explicación
```

### 4.2 Stopwords Personalizadas del Dominio

**Problema:** Stopwords genéricas de NLTK no cubren vocabulario del dominio.

**Solución:** Agregamos stopwords específicas:

```python
DOMAIN_STOPWORDS = {
    'trabajo', 'servicio', 'experiencia', 'años',
    'profesional', 'atención', 'calidad', ...
}
```

**Impacto:** +15% de precisión en keywords matched.

### 4.3 Expansión de Sinónimos

**Problema:** Usuarios usan terminología variada:
- "plomero" vs "fontanero" vs "gasfiter"
- "fuga" vs "goteo" vs "filtración"

**Solución:** Diccionario de sinónimos manual:

```python
SYNONYMS = {
    'plomero': ['fontanero', 'gasfiter', 'tubero'],
    'fuga': ['goteo', 'filtración', 'derrame'],
    ...
}
```

**Recall:** ~25% mayor con expansión de sinónimos.

### 4.4 Formas de las Palabras

**Problema:** TF-IDF solo casa palabras idénticas. «nevera» no encontraba a quien escribió «neveras», ni «instalar» a quien ofrece «instalación de cerraduras».

**Solución** (`users/services/text_normalization.py`):

1. `preprocess_text` pasa cada palabra a singular con las reglas regulares del español: «neveras» → «nevera», «paredes» → «pared», «luces» → «luz». Las palabras siguen enteras, así que sirven para explicar los resultados (punto 3).
2. El vectorizador cuenta la raíz Snowball de cada palabra (de NLTK, que ya era dependencia): «instalar», «instalación» e «instalaciones» → «instal». Las tildes se quitan antes de sacar la raíz, para que «instalacion» o «tuberia» escritas sin tilde den lo mismo.
3. La explicación (`matched_keywords`, `top_bio_terms`) muestra la palabra de la consulta o de la biografía, no la raíz.
4. El modelo se guarda en caché con otra clave (`recommendation_model_data:v2`): un modelo entrenado con el preprocesado anterior no casaría con las consultas nuevas.

**Cómo se eligió:** con las 60 consultas de desarrollo de la evaluación offline (`users/search_eval`), medido el 4 de diciembre de 2026 sobre `d282a49` con TF-IDF ya ordenado por similitud. NDCG@5:

| Variante | TF-IDF | Híbrido |
|---|---|---|
| Sin cambios | 0.469 | 0.492 |
| Solo singular | 0.641 | 0.672 |
| Solo raíz Snowball | 0.686 | 0.709 |
| Singular y raíz | 0.703 | 0.720 |
| Singular y raíz, quitando las tildes antes (la elegida) | 0.696 | 0.724 |
| N-gramas de letras (de 3 a 5) | 0.721 | 0.721 |

Con las mismas consultas escritas sin tildes, «singular y raíz» baja a 0.697 y 0.713, y la elegida da lo mismo. Los n-gramas de letras puntúan parecido, pero sus términos son trozos de palabra («nev», «ever») que no sirven para explicar un resultado.

**Resultado con las 100 consultas** (medido con PostGIS el 7 de diciembre de 2026 con la evaluación offline, top_n=10, sin ubicación; «antes» es el mismo código sin este cambio, medido ese día):

| Estrategia | NDCG@5 | MRR@10 | Sin resultados |
|---|---|---|---|
| TF-IDF | 0.466 → 0.720 | 0.638 → 0.926 | 18% → 0% |
| Híbrido | 0.488 → 0.738 | 0.653 → 0.932 | 18% → 0% |

En las 40 consultas de prueba, que no se miraron para elegir, TF-IDF pasa de 0.460 a 0.756 y el híbrido de 0.480 a 0.760.

Estas cifras cuentan con TF-IDF ordenado por similitud antes de recortar (commit `90a54be`). Sin ese arreglo, medido el mismo día, TF-IDF se queda en 0.502: ahora casan más trabajadores con cada consulta, y quedarse con los primeros en el orden de la base cuesta mucho más. El híbrido, que reordena a sus candidatos, da 0.739.

**Lo que no resuelve:** sinónimos que no están en la lista («pasto» y «césped»), algunas formas del verbo (Snowball da raíces distintas a «gotea» y a «gotean» o «goteando») y palabras con dos sentidos («llave» del lavamanos y de la puerta). Las faltas de ortografía («electrisista») se tratan en §4.5.

### 4.5 Faltas de Ortografía

**Problema:** quien busca escribe deprisa y desde el teléfono: «electrisista», «labar el tanque», «cambiarr la llave». La palabra con la falta no está en el índice, así que la búsqueda se queda sin ella, que suele ser la importante.

**Solución** (`users/services/spelling.py`): antes de preprocesar la consulta, cada palabra que el índice no conoce se cambia por la más parecida de las que sí conoce. El vocabulario es el del corpus de TF-IDF, más los sinónimos y las palabras de oficio, y se guarda en la caché con el modelo (clave `recommendation_model_data:v3`; `v4` desde que conoce las palabras de oficio de §4.6).

1. No se tocan las palabras conocidas (tal cual o por su raíz: «instalar» si una biografía dice «instalación»), las stopwords ni las de menos de cuatro letras.
2. Por cómo suena: una clave fonética del español junta c/s/z, b/v, ll/y, g/j, rr/r, la h muda y las tildes, así que «electrisista» da la misma clave que «electricista». Si varias palabras suenan igual, gana la que sale en más biografías.
3. Por ediciones (una letra que sobra, falta o cambia, o dos traspuestas), desde cinco letras:
   - palabras del vocabulario a una edición, o a dos desde nueve letras;
   - formas a una edición cuya raíz está en el índice aunque la forma exacta no salga en ninguna biografía («labar» → «lavar», porque una dice «lavado»). Solo valen las que borran una letra, trasponen dos o no cambian cómo suena la palabra.

   Gana la de menos ediciones, después la que suena igual y después la de la raíz más frecuente.

La respuesta de la API trae las correcciones en `spelling_corrections`, para que la interfaz pueda decir qué se buscó. La detección del oficio del híbrido ya no depende de las tildes: «tuberia» cuenta como «tubería».

**Cómo se eligió:** a cada consulta de la evaluación offline se le metió una falta, con reglas fijadas antes de medir: una fonética (c/s/z, b/v, ll/y, h muda, g/j, rr/r o una tilde que falta) y otra de tecleo (borrar, duplicar o trasponer una letra, o pulsar una tecla vecina). Salen 84 variantes fonéticas (en 16 consultas no hay dónde meterla) y 100 de tecleo. Los diseños se compararon con las 60 consultas de desarrollo el 5 de diciembre de 2026, sobre `afc7898`, con una réplica sin base de datos de las dos estrategias (TF-IDF ya ordenado por similitud, como en §4.4; sin corrección da las mismas cifras que PostGIS). NDCG@5 del híbrido, y cuántas de 32 consultas de otros temas («precio del dólar hoy», «tutor de química») reciben resultados:

| Diseño | Sin faltas | Faltas fonéticas | Faltas de tecleo | Otros temas con resultados |
|---|---|---|---|---|
| Sin corrección | 0.724 | 0.637 | 0.581 | 9 |
| Solo ediciones en el vocabulario | 0.725 | 0.663 | 0.704 | 10 |
| Solo por cómo suena | 0.727 | 0.698 | 0.591 | 9 |
| Sonido y ediciones en el vocabulario | 0.725 | 0.696 | 0.704 | 10 |
| Lo anterior y formas con raíz conocida, con cualquier edición | 0.723 | 0.723 | 0.706 | 14 |
| Lo anterior y formas con raíz conocida, solo ediciones seguras (la elegida) | 0.725 | 0.723 | 0.720 | 10 |

Con cualquier edición salían palabras inventadas que compartían raíz con otra: 12 de las 60 consultas sin faltas cambiaban alguna palabra, como «mover» → «moher» (por «moho») o «abrir» → «airir» (por «aire»).

**Resultado con las 40 consultas de prueba**, que no se miraron para elegir (mismo día y misma réplica, con el código del motor, que corrige igual que el prototipo medido en los 316 textos: consultas, variantes y otros temas):

| Híbrido, NDCG@5 | Sin faltas | Faltas fonéticas | Faltas de tecleo |
|---|---|---|---|
| Sin corrección | 0.760 | 0.673 | 0.615 |
| Con corrección | 0.758 | 0.741 | 0.752 |
| Diferencia media por consulta (IC 95%) | -0.002 (de -0.006 a 0.000) | +0.068 (de +0.005 a +0.149) | +0.137 (de +0.054 a +0.234) |

El intervalo sale de un bootstrap pareado con 10.000 remuestreos. En TF-IDF: 0.756 → 0.755 sin faltas, 0.658 → 0.739 con las fonéticas y 0.601 → 0.744 con las de tecleo.

Con PostGIS y el motor real (el mismo día, con la evaluación, el arreglo del orden, las formas de las palabras y esta rama juntos), las 284 consultas (100 sin faltas, 84 y 100 con una falta) dan las mismas cifras por consulta que la réplica, con corrector y sin él, así que los intervalos son los mismos. El 7 de diciembre de 2026, con esta rama ya sobre master (`4281b1f`, que trae la evaluación, el arreglo del orden y las formas de las palabras), PostGIS volvió a dar las mismas 1.136 cifras por consulta, y el recuento de palabras cambiadas y de consultas de otros temas con resultados (abajo) salió igual.

**Lo que cuesta:**

- Sin un diccionario de español, una palabra bien escrita que no sale en ninguna biografía puede cambiarse por otra. De las 100 consultas sin faltas, 9 cambian alguna palabra: 2 son faltas de verdad («electrisista», «urjente») y 7 son palabras bien escritas («seguido» → «segundo», «soldar» → «solar», «noche» → «coche», «pasto» → «paso», «poner» → «power», «saltó» → «salo», «calienta» → «calenta»). Tres de esas consultas bajan (la que más, «los bombillos titilan y se funden seguido», de 0.372 a 0.234) y la de «electrisista» sube de 0.748 a 0.981.
- Una consulta de otro tema pasa a dar resultados: «precio del dólar hoy» busca «solar».
- Tiempo, medido tres veces el 7 de diciembre de 2026: de 1.7 a 1.8 ms de media por consulta y 8.2 ms como mucho (316 textos, en WSL, con el vocabulario de las 46 biografías de la evaluación: 506 palabras). Construir el corrector tarda de 2 a 3 ms y ocupa 29 KB en la caché. La búsqueda por ediciones recorre el vocabulario, así que con muchos más trabajadores tardará más.

**Lo que no se confirmó en prueba:** las formas con raíz conocida subían el híbrido en desarrollo (de 0.696 a 0.723 con faltas fonéticas y de 0.704 a 0.720 con las de tecleo). En prueba el híbrido da lo mismo con ellas que sin ellas (0.741 y 0.752), y TF-IDF con faltas fonéticas baja de 0.741 a 0.739. Se dejan porque cubren un caso real, el verbo de la consulta frente al sustantivo de la biografía («labar» cuando la biografía dice «lavado»), y en prueba no empeoran el híbrido.

**Lo que no resuelve:** las faltas que dan otra palabra que el índice conoce (para eso hace falta el contexto), las palabras de menos de cuatro letras y las palabras bien escritas que se corrigen sin necesidad, que pedirían un diccionario de español.

### 4.6 Detección del Oficio

**Problema:** el híbrido suma 0.3 a los trabajadores del oficio que pide la consulta, y el fallback solo muestra a los de ese oficio. El motor reconocía el oficio con cuatro o cinco palabras por oficio y las buscaba como trozo de texto: no veía ninguno en «se me tapó el lavaplatos», «se saltó el taco» ni «la pared tiene grietas grandes», y en «la lavadora no centrifuga» encontraba «fuga» y elegía plomero. Además lo buscaba en la consulta preprocesada, que lleva los sinónimos de TF-IDF: «baño» trae «sanitario» e «inodoro». Medido el 9 de diciembre de 2026 sobre `b3cbcd4`, acertaba en 49 de las 100 consultas de la evaluación.

**Solución** (`users/services/trade_detection.py`):

1. El oficio se busca en lo que escribió la persona, después de corregir las faltas (`correct_spelling`), y no en la consulta preprocesada.
2. Las palabras se comparan enteras: «fuga» ya no casa dentro de «centrifuga», ni «mueble» dentro de «inmueble».
3. Cada oficio tiene dos listas:
   - el oficio, nombrado o por un trabajo que solo hace él («plomero», «pintar», «impermeabilizar»), que se compara por la raíz para que cuenten «pintarlas» o «eléctrica»;
   - las cosas, sus partes y sus problemas, con las palabras que se usan aquí («lavaplatos», «sanitario», «breaker», «taco», «pañete», «gotera», «clóset», «comején»), que se comparan por la palabra en singular y sin tildes, porque la raíz juntaría «puerta» con «puerto» o «calentador» con «calentar».

   Una expresión de varias palabras («polo a tierra», «llave de paso») cuenta cuando sus palabras salen seguidas.
4. Decide primero la lista del oficio y, si no decide, la de las cosas entre los oficios empatados: «barnizar las puertas de madera» es de pintor. Otra lista reúne oficios que la app no tiene como categoría propia (cerrajería, aire acondicionado, vidrios, jardinería, fumigación): si gana, o si empatan dos oficios, no se detecta ninguno. Así «cambiar la chapa de la puerta» ya no va a carpintería.
5. El corrector de §4.5 conoce las palabras nuevas, así que el modelo se guarda con otra clave (`recommendation_model_data:v4`).

**Cómo se eligió:** las listas se ajustaron con las 60 consultas de desarrollo de la evaluación y con las 37 descripciones de desarrollo de la evaluación de «Cuéntame qué pasa» (IA-02, todavía fuera de master), que usará esta misma detección cuando no haya modelo. Las 40 consultas de prueba se midieron una sola vez, al final, el 9 de diciembre de 2026, con la réplica sin base de datos de §4.5, ahora con el corrector construido como en `train_model`. Sobre `b3cbcd4`, esa réplica da las mismas cifras que PostGIS en `users/search_eval/baseline.json` (0.720, 0.738 y 0.291). Ese mismo día, la evaluación con PostGIS sobre `b3cbcd4` y sobre `9eb8b52`, el commit de este cambio, dio los mismos valores que la réplica en cada consulta y cada métrica.

| Consultas | Oficio bien detectado | NDCG@5 TF-IDF | NDCG@5 Híbrido | NDCG@5 Fallback |
|---|---|---|---|---|
| 60 de desarrollo | 28 → 59 | 0.697 → 0.697 | 0.725 → 0.791 | 0.270 → 0.566 |
| 40 de prueba | 21 → 32 | 0.755 → 0.755 | 0.758 → 0.795 | 0.323 → 0.487 |
| Las 100 | 49 → 91 | 0.720 → 0.720 | 0.738 → 0.793 | 0.291 → 0.534 |

«Bien detectado» es el oficio de la consulta cuando la app lo tiene como categoría, y ninguno cuando no lo tiene (cerrajería, electrodomésticos...). Con el híbrido mejoran 27 consultas, empeora 1 y 72 quedan igual; con el fallback mejoran 43 y empeoran 2. TF-IDF no cambia: el corrector corrige igual 99 de las 100 consultas, y en la otra deja de cambiar «pasto» por «paso».

**Lo que no resuelve:**

- Palabras que no están en las listas: «cisterna», «pañetar», «repintar», «silla», «mecedora», «laminado».
- Palabras con dos sentidos, que se dejaron fuera: «humedad» (de albañil o de pintor), «llave» (del lavamanos o de la puerta), «toma» (también es verbo), «piso» (también es una planta del edificio) y «construir» (también se construyen clósets). «construir un segundo piso» se reconocía antes gracias a un sinónimo de TF-IDF («construir» trae «albañil») y ahora no.
- Un trabajo del oficio pesa más que las cosas aunque no sea lo principal: «remodelar la cocina y cambiar el cableado» sale de albañil.
- «soldar la bisagra del portón» es de herrería, pero «soldar» no está en la lista de otros oficios y la bisagra la lleva a carpintería. Es la consulta que empeora con el híbrido (de 0.920 a 0.651).
- Las consultas en inglés: las listas solo tienen palabras en español, como antes.

---

## 5. Estrategias de Ranking

### 5.1 Estrategia Híbrida (Recomendada)

**Quién compite:** los trabajadores que encuentra TF-IDF (hasta el doble de los que se piden) y, si la consulta pide un oficio (§4.6), todos los demás de ese oficio. TF-IDF solo encuentra a quien comparte alguna palabra con la consulta: con «el breaker se baja a cada rato», a uno de los siete electricistas de la evaluación. Los que entran por el oficio pasan por los mismos filtros (verificado, rol, rating, distancia) y llevan su propia similitud, que es 0 si no comparten ninguna palabra. Si la consulta no pide un oficio, solo compiten los de TF-IDF.

**Score final:** la suma de cuatro componentes, cada uno de 0 a 1 por su peso. Los pesos dependen de si la consulta pide un oficio (`HYBRID_WEIGHTS`) o no (`HYBRID_WEIGHTS_NO_PROFESSION`); los de §2.2 y §5.2 son estos últimos.

| Componente | Valor | Peso con oficio | Peso sin oficio |
|------------|-------|-----------------|-----------------|
| Similitud | Coseno TF-IDF entre la consulta y el texto del trabajador (biografía y oficio) | 0.4 | 0.5 |
| Oficio | 1 si el trabajador es del oficio que pide la consulta | 0.3 | 0 |
| Rating | `average_rating / 5` | 0.2 | 0.3 |
| Proximidad | `1 - distancia / max_distance_km` (50 km si no se pide otra), y 0 si falta la ubicación del cliente o la del trabajador. La distancia llega hasta la zona del trabajador, no hasta su punto exacto (`users/public_location.py`) | 0.1 | 0.2 |

**Qué se explica:** `matched_keywords` trae las palabras en común y `score_breakdown`, lo que suma cada componente. Quien no comparte ninguna palabra lleva `matched_keywords` vacío y 0.3 en `profession_boost`. La respuesta de la API no incluye `score_breakdown`: el motivo va en el texto de `explanation`, que en ese caso dice «coincide por su oficio» en lugar de las palabras en común. El texto dice qué coincidió y no qué busca la persona, para que siga siendo verdad cuando el oficio se lee mal.

**Qué se ganó** al hacer competir a todos los del oficio (commit `46aaa08`, medido el 22 de diciembre de 2026 con la evaluación offline): el NDCG@5 del híbrido sube de 0.791 a 0.917 en las 60 consultas de desarrollo, con las que se ajustaron las palabras del oficio, y de 0.795 a 0.861 en las 40 de prueba (+0.067, de +0.009 a +0.120; 14 mejoran y 1 empeora). Las 32 consultas sin oficio detectado reciben la misma lista que antes. Lo notan las búsquedas que usan el híbrido: todas las del servidor MCP y todas las de la web (hasta el PR 34 del frontend, solo cuando el cliente compartía su ubicación).

**El riesgo:** si el oficio se lee mal, la lista se llena de ese oficio. Pasa en 2 de las 100 consultas: «soldar la bisagra del portón» se lee como carpintería y baja de 0.651 a 0 (los dos herreros pasan de los puestos 2 y 4 al 7 y al 9), y «voy a remodelar el baño y hay que mover los puntos de agua» se lee como albañilería y baja de 0.512 a 0.161.

### 5.2 Justificación de Pesos

| Componente | Peso | Justificación |
|------------|------|---------------|
| TF-IDF | 50% | Relevancia semántica es crítica |
| Rating | 30% | Calidad del servicio importante |
| Proximidad | 20% | Conveniente pero no esencial |

**Alternativas consideradas:**
- 70-20-10: Demasiado ML-heavy, ignora calidad
- 33-33-33: Sin priorización, resultados mediocres
- **50-30-20**: Balance óptimo (actual) ✅

---

## 6. Evaluación y Métricas

### 6.1 Métricas Offline

**Precision@K:** Fracción de resultados relevantes en top-K
```
P@5 = (resultados relevantes en top 5) / 5
```

**Mean Reciprocal Rank (MRR):** Posición del primer resultado relevante
```
MRR = 1 / rank_of_first_relevant
```

**Ejemplo:**
```
Query: "plomero urgente"
Resultados: [Plomero₁, Electricista, Plomero₂, ...]
MRR = 1/1 = 1.0 (primer resultado correcto)
```

### 6.2 Métricas Online (A/B Testing)

Salen de `RecommendationLog`, que guarda cada búsqueda con los trabajadores que devolvió, en orden (`top_worker_ids`). El frontend registra lo que el cliente hace con esa lista:

- **Clic:** al abrir un perfil desde los resultados, `POST /api/users/workers/recommend/{log_id}/click/` guarda el trabajador (`worker_clicked`) y su posición (`click_position`, desde 0). La posición sale de `top_worker_ids`, no del cliente. Cada búsqueda guarda un solo clic, el mejor situado, porque el MRR cuenta el primer resultado útil de la lista.
- **Contratación:** la orden que el cliente crea desde ese perfil lleva el `log_id` en `recommendation_log_id`, y la búsqueda guarda el trabajador en `worker_hired`. Cuenta la primera orden de cada búsqueda. Llegar al perfil desde los resultados también es un clic, así que la orden lo guarda si el clic no llegó. Si el `log_id` no vale (mal formado, de otro cliente o de una búsqueda donde no salía ese trabajador), la orden se crea igual y no se registra nada.

El endpoint de analytics (`GET /api/users/workers/recommendation-analytics/`) lo agrega por periodo y por estrategia:

**Click-Through Rate (CTR):**
```
CTR = búsquedas con clic / búsquedas
```

**Conversión:**
```
Conversión = búsquedas con contratación / búsquedas
```

**MRR de los clics:**
```
MRR = media de 1 / (click_position + 1) entre las búsquedas con clic
```

Las estrategias no se reparten al azar, así que la comparación por estrategia, la de este endpoint y la del panel de calidad, no dice cuál ordena mejor (eso se mide offline, §6.3):

- **Hasta el 22 de diciembre de 2026**, la web pedía `hybrid` cuando conocía la ubicación del cliente y `tfidf` cuando no. La comparación mezcla el efecto de la estrategia con el de tener ubicación.
- **Desde ese día** (PR 34 del frontend, publicado a las 18:19 UTC) pide siempre `hybrid`, con ubicación o sin ella, y el panel compara estrategias de épocas distintas: en `tfidf` quedan las búsquedas de antes; en `hybrid`, las de antes con ubicación y todas las de después. La diferencia puede venir de que cambiaron los clientes, los trabajadores o el motor.

Las del servidor MCP cuentan siempre en `hybrid`. Desde entonces, en `tfidf` solo entran las llamadas a la API que lo piden o que no dicen la estrategia, porque es la de por defecto.

**Response Time:**
```
Avg latency = Σ(response_time_ms) / total_queries
```

### 6.3 Resultados Medidos

Las cifras que había aquí (P@5 entre 0.60 y 0.82, MRR entre 0.70 y 0.90, CTR y latencia) eran estimaciones: nunca se midieron. Ahora hay una evaluación offline reproducible en `users/search_eval/`, con 100 consultas y 46 trabajadores ficticios y relevancia graduada de 0 a 2. Su README explica los datos, la regla de relevancia y cómo repetir la medición.

Medido con PostGIS el 22 de diciembre de 2026 sobre el commit `46aaa08` (100 consultas, top_n=10, sin ubicación del cliente):

| Métrica | TF-IDF | Fallback | Híbrido |
|---------|--------|----------|---------|
| NDCG@5 | 0.720 | 0.534 | 0.895 |
| MRR@10 | 0.925 | 0.707 | 0.981 |
| P@5 | 0.476 | 0.670 | 0.786 |
| Recall@10 | 0.612 | 0.714 | 0.911 |
| Sin resultados | 0% | 0% | 0% |

La primera medición (4 de diciembre de 2026, sobre `d282a49`) encontró que TF-IDF devolvía los resultados en el orden de la base y no por similitud; el commit `90a54be` los ordena por similitud y su NDCG@5 pasó de 0.456 a 0.466. También encontró que el 18 % de las consultas no recibía nada porque TF-IDF solo casaba palabras idénticas («nevera» no casaba con «neveras»); el commit `5f0b5b2` compara las formas de las palabras (sección 4.4), y con eso ninguna consulta se queda sin resultados y el NDCG@5 sube a 0.720 con TF-IDF y a 0.738 con el híbrido. El corrector de ortografía (commit `e092cbc`, sección 4.5) apenas cambia estas consultas, que están bien escritas: el NDCG@5 se queda igual con TF-IDF y con el híbrido, y el del fallback sube de 0.286 a 0.291. Reconocer el oficio por palabras enteras y con más vocabulario (commit `9eb8b52`, sección 4.6) sube el NDCG@5 del híbrido de 0.738 a 0.793 y el del fallback de 0.291 a 0.534; TF-IDF no usa el oficio y no cambia. Hacer competir en el híbrido a todos los trabajadores de ese oficio (commit `46aaa08`, sección 5.1) sube su NDCG@5 de 0.793 a 0.895 y su P@5 de 0.548 a 0.786. Las palabras con las que se reconoce el oficio se ajustaron con 60 de estas consultas; en las otras 40, las de prueba, el NDCG@5 pasa de 0.795 a 0.861. El detalle está en `users/search_eval/README.md`.

El CTR, la conversión y la latencia no se miden offline: salen del uso real, con el registro de la sección 6.2. Aquí todavía no hay cifras de uso real.

---

## 7. Optimizaciones de Performance

### 7.1 Caching con Redis

**Problema:** Entrenar TF-IDF en cada query es prohibitivo (~2s).

**Solución:** Cachear modelo entrenado en Redis:
```python
cache.set('recommendation_model_data', {
    'vectorizer': vectorizer,
    'tfidf_matrix': matrix,
    'worker_ids': ids
}, ttl=86400)  # 24h
```

**Impacto:** Latencia de 2000ms → 50ms (40x mejora)

### 7.2 Invalidación Inteligente

**Trigger:** Django signals cuando se actualiza WorkerProfile:
```python
@receiver(post_save, sender=WorkerProfile)
def invalidate_cache(sender, instance, **kwargs):
    cache.delete('recommendation_model_data')
```

**Trade-off:** Frescura de datos vs. performance

### 7.3 Rate Limiting

**Configuración:**
```python
THROTTLE_RATES = {
    'recommendation_search': '60/min',
    'recommendation_analytics': '30/min',
}
```

**Justificación:** Prevenir abuso sin impactar usuarios legítimos.

### 7.4 Operación

- **El índice se entrena solo**: el servidor lo hace al arrancar (`core/asgi.py`), y guardar el perfil de un trabajador lo borra (`users/signals.py`), así que la búsqueda siguiente lo vuelve a entrenar. No hace falta programarlo.
- **`python manage.py train_recommendation_model`** solo sirve con `USE_REDIS=True`, y con `--force` si ya hay un índice guardado. Sin Redis, cada proceso tiene su propia memoria: lo que entrena el comando se pierde al terminar.
- **`python manage.py validate_corpus --detailed`** dice cuántos trabajadores tienen la biografía vacía o con menos de 50 caracteres, y muestra los cinco primeros de cada grupo. Con `--fix-empty` escribe una básica en el perfil de quien no tiene ninguna. Sin Redis, la búsqueda no la ve hasta que el servidor vuelve a entrenar el índice: al arrancar, cuando alguien guarda un perfil de trabajador o a las 24 horas.

---

## 8. Trabajo Futuro

### 8.1 Corto Plazo (1-3 meses)

- [x] **Candidatos del híbrido**: puntuar también a los trabajadores del oficio detectado que no comparten ninguna palabra con la consulta. Hecho en el commit `46aaa08` (§5.1): medido el 22 de diciembre de 2026, el NDCG@5 sube de 0.795 a 0.861 en las consultas de prueba
- [ ] **Query expansion con Word2Vec**: Mejorar recall con embeddings de sinónimos aprendidos
- [ ] **Filtro colaborativo**: "Usuarios que contrataron X también contrataron Y"
- [ ] **Personalización**: Historial del usuario para reranking
- [ ] **Diccionario para el corrector**: una lista de palabras del español, con licencia compatible, para no cambiar palabras bien escritas que no salen en ninguna biografía (§4.5)

### 8.2 Mediano Plazo (3-6 meses)

- [x] **BERT para español**: medido con `multilingual-e5-small`, no ordena mejor que el motor actual (Decisiones Arquitectónicas, 2.1)
- [ ] **Feedback loop**: Reentrenamiento con clicks/conversiones
- [ ] **Multi-modal**: Agregar imágenes de trabajos previos

### 8.3 Largo Plazo (6+ meses)

- [ ] **Deep Learning Ranking**: Learning-to-Rank con neural nets
- [ ] **NER para entidades**: Extraer ubicaciones, urgencia, tipo de servicio
- [ ] **Chatbot conversacional**: Refinar necesidades con diálogo

---

## 9. Referencias

### Papers & Libros

1. Manning, C. D., Raghavan, P., & Schütze, H. (2008). _Introduction to Information Retrieval_. Cambridge University Press.

2. Salton, G., & Buckley, C. (1988). "Term-weighting approaches in automatic text retrieval." _Information Processing & Management_, 24(5), 513-523.

3. Aggarwal, C. C., & Zhai, C. (2012). _Mining Text Data_. Springer Science & Business Media.

4. Robertson, S. (2004). "Understanding inverse document frequency: On theoretical arguments for IDF." _Journal of Documentation_, 60(5), 503-520.

5. Cormack, G. V., Clarke, C. L. A., & Büttcher, S. (2009). "Reciprocal rank fusion outperforms Condorcet and individual rank learning methods." _SIGIR '09_, 758-759.

6. Wang, L., Yang, N., Huang, X., Yang, L., Majumder, R., & Wei, F. (2024). "Multilingual E5 Text Embeddings: A Technical Report." _arXiv:2402.05672_.

### Herramientas & Frameworks

- **scikit-learn**: Pedregosa et al. (2011). "Scikit-learn: Machine Learning in Python." _JMLR_, 12, 2825-2830.
- **NLTK**: Bird, S., Klein, E., & Loper, E. (2009). _Natural Language Processing with Python_. O'Reilly Media.
- **Django**: Django Software Foundation. _Django Documentation_. https://docs.djangoproject.com/

### Recursos Online

- TF-IDF Tutorial: https://monkeylearn.com/blog/what-is-tf-idf/
- Recommendation Systems: https://developers.google.com/machine-learning/recommendation
- A/B Testing Guide: https://www.optimizely.com/optimization-glossary/ab-testing/

---

## Apéndice: Ejemplo de Explicabilidad (XAI)

**Query del Usuario:**
```
"Necesito plomero urgente para reparar fuga de agua en el baño"
```

**Query Procesada:**
```
"plomero fontanero gasfiter urgente emergencia rápido reparar arreglar fuga goteo filtración agua baño sanitario"
```

**Top Recomendación:**
```json
{
  "worker": {
    "name": "Juan Pérez",
    "profession": "Plomero",
    "rating": 4.8
  },
  "score": 0.87,
  "explanation": {
    "matched_keywords": ["plomero", "reparar", "fuga", "agua"],
    "top_bio_terms": ["plomería", "reparación", "emergencias", "fugas"],
    "score_breakdown": {
      "tfidf_score": 0.45,
      "rating_boost": 0.29,
      "proximity_boost": 0.13,
      "total": 0.87
    }
  }
}
```

**Interpretación:**
- **Alta similitud semántica** (0.45): Bio menciona exactamente los términos buscados
- **Excelente rating** (4.8/5 = 0.29 boost)
- **Cercanía geográfica** (2.3km = 0.13 boost)
- **Score final:** 87% de relevancia

---

**Fin del Documento**
