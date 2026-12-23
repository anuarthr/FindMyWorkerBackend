---
title: Buscar un trabajador
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/buscar.md
read_on: 2026-12-23
code: users/filters.py, users/views_public.py, users/services/recommendation_engine.py
---

## Maneras de buscar

En la lista de trabajadores puedes buscar por nombre, por oficio o por palabras de la presentación, con tildes o sin ellas. También puedes filtrar por oficio, por tarifa, por calificación mínima y por cercanía.

## Cómo se ordenan los resultados de la búsqueda inteligente

Cuando tu búsqueda menciona un oficio, el orden sale de cuatro cosas: el parecido entre lo que escribes y el perfil (40 %), que el oficio sea el que pides (30 %), la calificación (20 %) y la cercanía (10 %). Si no menciona ningún oficio, cuentan el parecido (50 %), la calificación (30 %) y la cercanía (20 %). Sin tu ubicación, la cercanía no suma. Ese es el porcentaje de coincidencia que ves.
