---
title: Qué significa que un trabajador esté verificado
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/verificacion.md
read_on: 2026-12-23
code: users/views/user_views.py, users/models.py, orders/serializers.py, users/services/recommendation_engine.py, users/views_public.py
---

## Quién verifica

«Verificado» significa que un administrador de FindMyWorker aprobó el perfil del trabajador. El perfil no guarda documentos ni certificados, así que la marca no dice qué títulos o antecedentes tiene esa persona.

## Qué cambia con la verificación

Solo se puede enviar una solicitud a un trabajador verificado, y la búsqueda inteligente solo recomienda verificados. En la lista general también aparecen los que aún no lo están, siempre después de los verificados si no eliges otro orden.
