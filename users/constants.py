"""
Constantes del módulo Portfolio.

Centraliza valores de configuración para evitar números mágicos.
Sigue principios de Clean Code.
"""

# ============================================================================
# CONFIGURACIÓN DE CARGA DE IMÁGENES
# ============================================================================

MAX_IMAGE_SIZE_MB = 5  # Aumentado para soportar cámaras modernas
MAX_IMAGE_SIZE_BYTES = MAX_IMAGE_SIZE_MB * 1024 * 1024

ALLOWED_IMAGE_EXTENSIONS = ["jpg", "jpeg", "png", "webp"]

ALLOWED_IMAGE_MIME_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp",
}

# ============================================================================
# CONFIGURACIÓN DE PROCESAMIENTO DE IMÁGENES
# ============================================================================

MAX_IMAGE_WIDTH = 1600  # Ancho máximo, mantiene aspect ratio
MAX_IMAGE_MEGAPIXELS = 14  # Leer una imagen mayor puede llenar la memoria del servidor (512 MB)

IMAGE_QUALITY_JPEG = 80
IMAGE_QUALITY_WEBP = 80
IMAGE_QUALITY_PNG_OPTIMIZE = True
