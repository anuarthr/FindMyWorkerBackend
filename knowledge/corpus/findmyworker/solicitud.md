---
title: Enviar una solicitud a un trabajador
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/solicitud.md
read_on: 2026-12-23
code: orders/serializers.py, orders/views/order_views.py, orders/permissions.py
---

## Cómo se contrata

Desde el perfil de un trabajador verificado envías una solicitud con la descripción del trabajo. La solicitud queda «Pendiente» hasta que el trabajador la acepta o la rechaza. No puedes enviarte una solicitud a ti mismo.

## Qué pasa cuando la acepta

La orden pasa a «Aceptada» y la tarifa por hora queda fija para esa orden: si el trabajador cambia su tarifa después, tus horas se siguen calculando con la que tenía al aceptar.
