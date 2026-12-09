"""
Clave del modelo de recomendación en la caché.

Está aparte de recommendation_engine.py para que users.signals pueda borrar el modelo
guardado sin importar el motor: el motor importa scikit-learn, y users.signals se carga
en todos los procesos de Django, también en migrate y en boot_tasks, que nunca buscan.
Este módulo no debe importar nada pesado.
"""

# Cambia con el preprocesado o con lo que se guarda: un modelo guardado con el
# anterior no casaría con las consultas nuevas (en Redis dura 24 h).
# v3: el corrector de ortografía va con el modelo.
MODEL_CACHE_KEY = 'recommendation_model_data:v3'
