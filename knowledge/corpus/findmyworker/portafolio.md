---
title: El portafolio de fotos del trabajador
kind: app
url: https://github.com/anuarthr/FindMyWorkerBackend/blob/master/knowledge/corpus/findmyworker/portafolio.md
read_on: 2026-12-23
code: users/views/portfolio_views.py, users/constants.py, users/models.py, users/permissions.py
---

El trabajador puede subir fotos de sus trabajos con un título y una descripción, y asociarlas a una orden de FindMyWorker. Cada foto pesa como máximo 5 MB y debe ser JPG, PNG o WebP. El portafolio es público. Solo su dueño o un administrador pueden cambiar o borrar una foto.
