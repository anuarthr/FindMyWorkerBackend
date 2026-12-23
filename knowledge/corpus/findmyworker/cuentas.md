---
title: Crear una cuenta en FindMyWorker
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/cuentas.md
read_on: 2026-12-23
code: users/serializers.py, users/signals.py, core/settings.py
---

## Qué cuentas se pueden crear

Al registrarte eliges si eres cliente o trabajador. Se piden el correo y una contraseña; el nombre y el apellido se pueden añadir. Cada correo sirve para una sola cuenta. Si te registras como trabajador, tu perfil de trabajador se crea solo.

## Requisitos de la contraseña

La contraseña debe tener al menos 8 caracteres, no puede ser solo números, no puede ser una de las más comunes y no puede parecerse demasiado a tu nombre o a tu correo.
