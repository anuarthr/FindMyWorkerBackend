---
title: Los estados de una orden
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/estados.md
read_on: 2026-12-23
code: orders/models.py, orders/serializers.py, orders/permissions.py, orders/signals.py
---

## De la solicitud al trabajo terminado

Una orden pasa por «Pendiente», «Aceptada», «En curso» y «Completada». El trabajador la acepta. Pasa a «En curso» cuando el trabajador registra las primeras horas o cuando el cliente simula el pago. El cliente la marca como terminada. Una orden completada o cancelada ya no cambia de estado.

## Marcar como terminado

Solo el cliente puede marcar la orden como terminada, y hace falta que haya horas aprobadas: sin ellas el precio es cero y la orden no se puede completar.
