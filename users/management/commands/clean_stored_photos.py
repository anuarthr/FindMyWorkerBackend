"""
Management command for the photos that are already in the media storage.

Usage:
    python manage.py clean_stored_photos             # only counts, changes nothing
    python manage.py clean_stored_photos --rewrite   # stores them again

New uploads are stored upright and without EXIF or XMP (users/photos.py). This command
goes through every stored file and counts the photos that have a location in them; with
--rewrite it stores each of those again as if it were a new upload. The name stays the
same, so no URL changes, and the database is not read or written: files that no row uses
any more are included too.

It works on the storage the settings point to. Render's free plan has no shell: to run it
on the production bucket, see docs/DEPLOYMENT.md, section 3. It can be stopped and run
again at any moment, because a photo that is already clean is left as it is.
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage, storages
from django.core.management.base import BaseCommand, CommandError
from PIL import ExifTags, Image

from users.photos import FORMATS, clean_photo


def stored_files(folder=""):
    """Name of every file in the media storage, folder by folder."""
    folders, files = default_storage.listdir(folder)
    for name in files:
        yield f"{folder}{name}"
    for name in folders:
        yield from stored_files(f"{folder}{name}/")


def has_location(photo):
    """Whether the file says where the photo was taken, in its EXIF or in its XMP."""
    with Image.open(photo, formats=list(FORMATS)) as image:
        gps = image.getexif().get_ifd(ExifTags.IFD.GPSInfo)
        return ExifTags.GPS.GPSLatitude in gps or b"GPSLatitude" in image.info.get("xmp", b"")


def overwriting_storage():
    """The media storage, set to write over a file instead of looking for a free name."""
    config = storages.backends["default"]
    option = "file_overwrite" if settings.USE_S3 else "allow_overwrite"
    return storages.create_storage({**config, "OPTIONS": {**config.get("OPTIONS", {}), option: True}})


class Command(BaseCommand):
    help = "Count the stored photos that have a location in them and, with --rewrite, store them without it."

    def add_arguments(self, parser):
        parser.add_argument(
            "--rewrite",
            action="store_true",
            help="Store those photos again, clean and under the same name. Without it, nothing changes.",
        )

    def handle(self, *args, **options):
        self.stdout.write(f"Media storage: {default_storage.__class__.__name__} ({settings.MEDIA_URL})")
        try:
            names = list(stored_files())
        except FileNotFoundError:  # local disk: the folder appears with the first upload
            names = []

        storage = overwriting_storage() if options["rewrite"] else None
        located, unreadable, failed = [], [], []
        for name in names:
            with default_storage.open(name) as stored:
                photo = ContentFile(stored.read())
            try:
                if not has_location(photo):
                    continue
            except Exception:  # Pillow raises almost anything with a broken file
                unreadable.append(name)
                continue
            located.append(name)
            if storage:
                try:
                    storage.save(name, clean_photo(photo))
                except ValidationError as error:
                    failed.append(f"{name}: {' '.join(error.messages)}")

        self._list("With a location", located)
        self._list("Not a JPG, PNG or WEBP photo, or damaged (left as they are)", unreadable)
        self.stdout.write(f"Files: {len(names)}. Photos with a location: {len(located)}.")
        if failed:
            self._list("Could not be stored again", failed)
            raise CommandError(f"Photos that still have a location: {len(failed)}. Replace or delete them by hand.")
        if located and storage:
            self.stdout.write(self.style.SUCCESS("They were stored again without it."))
        elif located:
            self.stdout.write("Nothing was changed. Run it with --rewrite to store them without it.")

    def _list(self, title, names):
        if names:
            self.stdout.write(f"{title}:")
            for name in names:
                self.stdout.write(f"  {name}")
