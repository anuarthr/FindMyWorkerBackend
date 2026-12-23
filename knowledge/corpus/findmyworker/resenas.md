---
title: Calificar a un trabajador
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/resenas.md
read_on: 2026-12-23
code: orders/serializers.py, orders/views/review_views.py, orders/signals.py, orders/models.py
---

## Quién puede dejar una reseña

Solo el cliente de una orden completada, y una sola reseña por orden. Lleva de 1 a 5 estrellas, un comentario de al menos 10 caracteres y, si quieres, una foto.

## La calificación del trabajador

La calificación de su perfil es el promedio de las estrellas de todas sus reseñas. Se recalcula cada vez que llega una nueva.
