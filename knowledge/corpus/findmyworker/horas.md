---
title: Registrar y aprobar las horas de trabajo
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/horas.md
read_on: 2026-12-23
code: orders/views/hours_views.py, orders/serializers.py, orders/models.py
---

## Registrar horas (trabajador)

El trabajador anota las horas de cada día: un registro por día y por orden, de más de 0 y hasta 24 horas, sin fechas futuras. Solo puede hacerlo con la orden «Aceptada» o «En curso».

## Aprobar horas (cliente)

El cliente revisa cada registro y lo aprueba. También puede quitar la aprobación mientras la orden siga abierta. Solo las horas aprobadas cuentan para el precio.

## Corregir horas

El trabajador puede editar o borrar un registro mientras el cliente no lo haya aprobado. Si ya está aprobado, el cliente tiene que quitar la aprobación primero. Con la orden completada las horas ya no se cambian.
