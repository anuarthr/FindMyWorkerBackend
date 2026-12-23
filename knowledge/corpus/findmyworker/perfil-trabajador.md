---
title: El perfil del trabajador
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/perfil-trabajador.md
read_on: 2026-12-23
code: users/models.py, users/serializers.py, orders/serializers.py
---

## Qué tiene el perfil

El trabajador indica su oficio, una presentación, sus años de experiencia, su tarifa por hora y su ubicación. Los oficios son plomero, electricista, albañil, pintor y carpintero; quien hace otra cosa elige «Otro».

## La tarifa por hora

Cada trabajador pone su propia tarifa por hora. FindMyWorker no fija precios. Sin una tarifa mayor que cero, un trabajador no puede recibir solicitudes.
