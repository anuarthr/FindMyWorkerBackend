---
title: El pago en FindMyWorker es una simulación
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/pago.md
read_on: 2026-12-23
code: orders/serializers.py, orders/models.py, orders/permissions.py
---

## No se cobra dinero

FindMyWorker no cobra ni transfiere dinero: el pago que muestra la aplicación es una simulación. No pide tarjeta ni cuenta bancaria. «Simular pago» solo cambia el estado de la orden a «En curso», y «en garantía» es el nombre de ese paso, no dinero guardado.

## Devoluciones

Como la aplicación no recibe dinero, tampoco puede devolverlo. Lo que el cliente y el trabajador se paguen entre ellos ocurre fuera de FindMyWorker.
