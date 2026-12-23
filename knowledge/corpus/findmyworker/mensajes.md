---
title: Los mensajes entre cliente y trabajador
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/mensajes.md
read_on: 2026-12-23
code: orders/consumers.py, orders/views/message_views.py
---

El chat pertenece a una orden: para escribirle a un trabajador primero le envías una solicitud. Solo lo ven el cliente y el trabajador de esa orden. Se puede escribir mientras la orden esté «Pendiente», «Aceptada» o «En curso»; cuando se completa o se cancela, el chat se cierra. Cada mensaje admite hasta 5000 caracteres.
