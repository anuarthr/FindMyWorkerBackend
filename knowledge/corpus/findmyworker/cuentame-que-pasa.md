---
title: «Cuéntame qué pasa»: describir el problema con tus palabras
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/cuentame-que-pasa.md
read_on: 2026-12-23
code: intake/service.py, intake/schema.py, intake/privacy.py, intake/models.py, intake/views.py
---

## Qué hace

Escribes qué se dañó o qué necesitas, en 10 a 1000 caracteres, y FindMyWorker lo convierte en una solicitud: el oficio, la urgencia, un resumen y las palabras para buscar. Puede contestar un modelo de lenguaje o, si no está disponible, unas reglas de palabras clave. No contrata a nadie: tú eliges al trabajador.

## Qué pasa con tus datos

Antes de enviar tu texto al modelo se quitan los correos, los enlaces, los teléfonos, las direcciones con número y los números de identificación que se reconocen por su forma. Los nombres no se detectan. El registro que se guarda de cada consulta no incluye el texto que escribiste.
