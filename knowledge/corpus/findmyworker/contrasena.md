---
title: Recuperar o cambiar la contraseña
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/contrasena.md
read_on: 2026-12-23
code: users/views/auth_views.py, core/settings.py
---

## Olvidé mi contraseña

En la pantalla de inicio de sesión, pide recuperar la contraseña y escribe tu correo. Si hay una cuenta con ese correo, te llega un enlace para elegir otra contraseña. El enlace dura 1 hora y deja de servir cuando cambias la contraseña. Por seguridad, la respuesta es la misma exista o no la cuenta.

## Cambiar la contraseña con la sesión abierta

Puedes cambiarla escribiendo la contraseña actual y la nueva. Las cuentas de demostración no pueden cambiarla, porque la comparten todos los visitantes.
