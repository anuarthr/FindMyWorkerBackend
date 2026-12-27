"""
Storage backend for media files (avatars, portfolio and review photos).

Supabase Storage only accepts object keys made of ASCII letters, digits and a
few symbols (VALID_OBJECT_KEY in src/storage/limits.ts of supabase/storage),
and it answers 400 Bad Request to any other key, even to the HeadObject that
Django sends to find a free name. Django keeps accented letters in file names,
so a photo named "demo_lucía_0.jpg" could not be uploaded. MediaStorage drops
the accents before the name reaches the bucket. The photos that people upload
get a random name in users/photos.py, so this is for any other file.
"""
import os
import unicodedata

from django.core.exceptions import SuspiciousFileOperation
from django.utils.text import get_valid_filename
from storages.backends.s3 import S3Storage


def _without_accents(text):
    """ASCII form of the text ("Muñoz" -> "Munoz"); letters with no ASCII form are dropped."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def ascii_file_name(name):
    """
    The file name with ASCII letters only: "Foto de la señora.JPG" -> "Foto_de_la_senora.JPG".

    A name with nothing left in ASCII (written only in another script) becomes
    "file" plus its extension.
    """
    stem, extension = os.path.splitext(name)
    try:
        stem = get_valid_filename(_without_accents(stem))
    except SuspiciousFileOperation:
        stem = "file"
    return stem + _without_accents(extension)


class MediaStorage(S3Storage):
    """S3-compatible bucket (Supabase Storage or AWS S3) whose object keys are always ASCII."""

    def get_valid_name(self, name):
        # FileField uploads pass through here with the base name of the file.
        return super().get_valid_name(ascii_file_name(name))
