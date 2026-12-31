"""
Fotos que sube la gente: la de perfil, las del portafolio y las de las reseñas.

Los tres campos son un PhotoField, y aquí está todo lo que se hace con una foto antes de
guardarla: comprobarla, enderezarla, reducirla, dejar solo la imagen, sin EXIF ni XMP, y
darle un nombre al azar.
"""
import uuid
from io import BytesIO

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import models
from django.db.models.fields.files import FieldFile, ImageFieldFile
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _
from PIL import Image, ImageOps

from .constants import (
    IMAGE_QUALITY_JPEG,
    IMAGE_QUALITY_PNG_OPTIMIZE,
    IMAGE_QUALITY_WEBP,
    MAX_IMAGE_MEGAPIXELS,
    MAX_IMAGE_WIDTH,
)
from .validators import validate_image_size

# Los formatos que se admiten: con qué extensión y con qué opciones se guarda cada uno.
FORMATS = {
    "JPEG": (".jpg", {"quality": IMAGE_QUALITY_JPEG, "optimize": True}),
    "PNG": (".png", {"optimize": IMAGE_QUALITY_PNG_OPTIMIZE}),
    "WEBP": (".webp", {"quality": IMAGE_QUALITY_WEBP}),
}


def clean_photo(upload):
    """
    La foto lista para guardar, en el formato en que llegó (JPEG, PNG o WEBP).

    Sale derecha, con MAX_IMAGE_WIDTH de ancho como mucho y escrita de nuevo: del fichero
    que llegó solo pasan la imagen, su transparencia y su perfil de color. El nombre es al
    azar. El resultado se recuerda en el propio fichero, porque una misma subida lo pide al
    validar y al guardar.

    Raises:
        ValidationError: si no es una foto de esos formatos, está dañada o tiene demasiados
            píxeles.
    """
    if not hasattr(upload, "_clean_photo"):
        try:
            upload._clean_photo = _rewrite(upload)
        except ValidationError:
            raise
        except Exception as error:  # Pillow lanza excepciones de todo tipo con un fichero dañado
            raise ValidationError(_("El archivo no es una foto JPG, PNG o WEBP, o está dañado.")) from error
    return upload._clean_photo


def _rewrite(upload):
    upload.seek(0)
    with Image.open(upload, formats=list(FORMATS)) as image:
        # MPO es un JPEG con varias tomas, como los que hacen algunos teléfonos.
        photo_format = "JPEG" if image.format == "MPO" else image.format

        # Un JPEG grande se lee ya reducido, que gasta menos memoria y menos tiempo. Con la
        # mitad de alto basta para que siga siendo nítido si después hay que girarlo.
        image.draft(None, (MAX_IMAGE_WIDTH, MAX_IMAGE_WIDTH // 2))
        if image.width * image.height > MAX_IMAGE_MEGAPIXELS * 1_000_000:
            raise ValidationError(
                _("La imagen supera el límite de %(limit)s megapíxeles.") % {"limit": MAX_IMAGE_MEGAPIXELS}
            )

        image.load()  # antes de enderezar: un fichero cortado tiene que fallar aquí
        try:
            ImageOps.exif_transpose(image, in_place=True)
        except Exception:
            pass  # Etiquetas mal escritas: la imagen está bien y se guarda como viene.

        if image.width > MAX_IMAGE_WIDTH:
            if image.mode in ("1", "P"):  # con paleta, Pillow reduce a saltos
                image = image.convert("RGBA")
            image.thumbnail((MAX_IMAGE_WIDTH, image.height), Image.Resampling.LANCZOS)

        image.info = {key: image.info[key] for key in ("transparency", "icc_profile") if key in image.info}
        extension, options = FORMATS[photo_format]
        output = BytesIO()
        image.save(output, photo_format, icc_profile=image.info.get("icc_profile"), **options)
    return SimpleUploadedFile(f"{uuid.uuid4().hex}{extension}", output.getvalue(), Image.MIME[photo_format])


def validate_photo(photo):
    """Responde 400, y no 500 al guardar, a lo que no se podría guardar como foto."""
    if isinstance(photo, FieldFile):  # así llega desde el modelo: el admin y full_clean()
        if photo._committed:
            return  # ya está guardada
        photo = photo.file
    validate_image_size(photo)
    clean_photo(photo)


class PhotoFieldFile(ImageFieldFile):
    """Por save() pasa toda foto nueva, y solo las nuevas, camino del almacenamiento."""

    def save(self, name, content, save=True):
        photo = clean_photo(content)
        super().save(photo.name, photo, save)  # con su nombre al azar, no con el que llegó


class PhotoField(models.ImageField):
    """ImageField que solo acepta fotos de verdad y las guarda con clean_photo()."""

    attr_class = PhotoFieldFile
    default_validators = [validate_photo]

    @cached_property
    def validators(self):
        # validate_photo ya mira el tamaño: sin esto, el portafolio lo diría dos veces.
        return [validator for validator in super().validators if validator is not validate_image_size]

    def deconstruct(self):
        # En la base de datos es un ImageField: cambiar uno por otro no pide una migración.
        name, _path, args, kwargs = super().deconstruct()
        return name, "django.db.models.ImageField", args, kwargs
