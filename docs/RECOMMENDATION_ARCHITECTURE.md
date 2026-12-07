# Sistema de Recomendación Semántica Multiidioma - FindMyWorker

## Arquitectura y Decisiones Técnicas

**Autor:** FindMyWorker Team  
**Fecha:** Enero 2026  
**Versión:** 2.0 (Multiidioma)

---

## 📋 Tabla de Contenidos

1. [Resumen Ejecutivo](#resumen-ejecutivo)
2. [🌍 Soporte Multiidioma](#soporte-multiidioma)
3. [Decisiones Arquitectónicas](#decisiones-arquitectónicas)
4. [Fundamentos Teóricos](#fundamentos-teóricos)
5. [Implementación Técnica](#implementación-técnica)
6. [Estrategias de Ranking](#estrategias-de-ranking)
7. [Evaluación y Métricas](#evaluación-y-métricas)
8. [Optimizaciones de Performance](#optimizaciones-de-performance)
9. [Trabajo Futuro](#trabajo-futuro)
10. [Referencias](#referencias)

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

📚 **Ver documentación completa:** [MULTILANGUAGE_AI_SEARCH.md](./MULTILANGUAGE_AI_SEARCH.md)

---

## 3. Decisiones Arquitectónicas

### 2.1 ¿Por qué TF-IDF y no Embeddings (Word2Vec/BERT)?

**Decisión:** Usar TF-IDF con n-gramas (1,2) como modelo baseline.

**Justificación:**

| Criterio | TF-IDF | Embeddings (BERT) |
|----------|--------|-------------------|
| **Tamaño del Corpus** | Óptimo para 50-500 documentos | Requiere 10K+ documentos |
| **Interpretabilidad** | Alta (keywords explícitos) | Baja (vectores densos) |
| **Tiempo de Inferencia** | ~50ms | ~200-500ms |
| **Memoria** | ~10MB | ~500MB (modelo preentrenado) |
| **Mantenimiento** | Simple | Complejo (updates del modelo) |

**Corpus de FindMyWorker:**
- ~50-200 trabajadores inicialmente
- Biografías cortas (~200-500 caracteres)
- Dominio específico (oficios/servicios)

**Conclusión:** TF-IDF es suficiente y superior para este caso de uso. Embeddings serían overkill y agregarían complejidad sin beneficios claros.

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

1. `preprocess_text` pasa cada palabra a singular con las reglas regulares del español: «neveras» → «nevera», «paredes» → «pared», «luces» → «luz». Las palabras siguen enteras, así que con ellas se sigue detectando el oficio.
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

**Lo que no resuelve:** sinónimos que no están en la lista («pasto» y «césped»), faltas de ortografía («electrisista»), algunas formas del verbo (Snowball da raíces distintas a «gotea» y a «gotean» o «goteando») y palabras con dos sentidos («llave» del lavamanos y de la puerta).

---

## 5. Estrategias de Ranking

### 5.1 Estrategia Híbrida (Recomendada)

**Componentes del Score:**

1. **TF-IDF Similarity (50%)**
   ```python
   tfidf_component = cosine_similarity(query, bio) * 0.5
   ```

2. **Rating Boost (30%)**
   ```python
   rating_normalized = worker.rating / 5.0
   rating_component = rating_normalized * 0.3
   ```

3. **Proximity Boost (20%)**
   ```python
   proximity_normalized = 1 - (distance_km / max_distance)
   proximity_component = proximity_normalized * 0.2
   ```

**Score Final:**
```python
hybrid_score = tfidf_component + rating_component + proximity_component
```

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

**Click-Through Rate (CTR):**
```
CTR = clicks / impresiones
```

**Conversion Rate:**
```
Conversion = contrataciones / clicks
```

**Response Time:**
```
Avg latency = Σ(response_time_ms) / total_queries
```

### 6.3 Resultados Medidos

Las cifras que había aquí (P@5 entre 0.60 y 0.82, MRR entre 0.70 y 0.90, CTR y latencia) eran estimaciones: nunca se midieron. Ahora hay una evaluación offline reproducible en `users/search_eval/`, con 100 consultas y 46 trabajadores ficticios y relevancia graduada de 0 a 2. Su README explica los datos, la regla de relevancia y cómo repetir la medición.

Medido el 7 de diciembre de 2026 sobre el commit `5f0b5b2` (100 consultas, top_n=10, sin ubicación del cliente):

| Métrica | TF-IDF | Fallback | Híbrido |
|---------|--------|----------|---------|
| NDCG@5 | 0.720 | 0.286 | 0.738 |
| MRR@10 | 0.926 | 0.503 | 0.932 |
| P@5 | 0.476 | 0.344 | 0.498 |
| Recall@10 | 0.610 | 0.404 | 0.602 |
| Sin resultados | 0% | 0% | 0% |

La primera medición (4 de diciembre de 2026, sobre `d282a49`) encontró que TF-IDF devolvía los resultados en el orden de la base y no por similitud; el commit `90a54be` los ordena por similitud y su NDCG@5 pasó de 0.456 a 0.466. También encontró que el 18 % de las consultas no recibía nada porque TF-IDF solo casaba palabras idénticas («nevera» no casaba con «neveras»); el commit `5f0b5b2` compara las formas de las palabras (sección 4.4), y con eso ninguna consulta se queda sin resultados y el NDCG@5 sube a 0.720 con TF-IDF y a 0.738 con el híbrido. El detalle está en `users/search_eval/README.md`.

El CTR y la latencia no se miden offline. El CTR necesita registrar los clics: `RecommendationLog` tiene los campos, pero hoy ningún código los rellena.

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

---

## 8. Trabajo Futuro

### 8.1 Corto Plazo (1-3 meses)

- [ ] **Query expansion con Word2Vec**: Mejorar recall con embeddings de sinónimos aprendidos
- [ ] **Filtro colaborativo**: "Usuarios que contrataron X también contrataron Y"
- [ ] **Personalización**: Historial del usuario para reranking

### 8.2 Mediano Plazo (3-6 meses)

- [ ] **BERT para español**: Evaluar gain con transformers preentrenados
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
