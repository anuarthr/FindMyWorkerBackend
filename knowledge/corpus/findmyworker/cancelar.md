---
title: Cancelar o rechazar una orden
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/cancelar.md
read_on: 2026-12-23
code: orders/permissions.py, orders/serializers.py
---

El cliente o el trabajador pueden cancelar una orden mientras esté «Pendiente» o «Aceptada». Cuando ya está «En curso», FindMyWorker no permite cancelarla. Una cancelación no se puede deshacer: hay que enviar otra solicitud. FindMyWorker no cobra ninguna penalización por cancelar.
