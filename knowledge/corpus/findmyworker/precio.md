---
title: Cómo se calcula el precio de una orden
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/precio.md
read_on: 2026-12-23
code: orders/models.py, orders/views/hours_views.py
---

El precio es el número de horas aprobadas por la tarifa por hora de la orden. Por ejemplo, 5 horas aprobadas a 30.000 pesos son 150.000 pesos. No es un precio cerrado desde el principio: sube o baja según las horas que el cliente apruebe. Los materiales no tienen un campo propio en la orden, así que ese total no los incluye.
