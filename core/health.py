"""
Comprobación de salud pública: GET /api/health/.

Responde 200 si el proceso está vivo y la base de datos contesta, y 503 si la base no
responde. No necesita sesión ni toca datos: solo ejecuta SELECT 1. La usa el ping
programado (.github/workflows/keep-alive.yml) para que la base tenga actividad y
Supabase no pause el proyecto.
"""
import logging

from django.db import connection
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

logger = logging.getLogger(__name__)


@never_cache
@require_safe
def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:  # noqa: BLE001 - cualquier fallo de la base cuenta como "no sano"
        logger.exception("Health check: the database did not answer")
        return JsonResponse({"status": "error", "database": "unreachable"}, status=503)
    return JsonResponse({"status": "ok", "database": "ok"})
