"""
Management command for the photos that are already in the media storage.

Usage:
    python manage.py clean_stored_photos                          # only counts, changes nothing
    python manage.py clean_stored_photos --rewrite                # stores them again
    python manage.py clean_stored_photos --rewrite-on YYYY-MM-DD  # the same, once on that day

New uploads are stored upright and without EXIF or XMP (users/photos.py). This command
goes through every stored file and counts the photos that have a location in them; with
--rewrite it stores each of those again as if it were a new upload. The name stays the
same, so no URL changes, and the database is not read or written: files that no row uses
any more are included too.

It works on the storage the settings point to. Render's free plan has no shell: there the
boot runs it, once, on the day that CLEAN_STORED_PHOTOS says (docs/DEPLOYMENT.md, section
3). It can be stopped and run again at any moment, because a photo that is already clean is
left as it is.
"""

from datetime import date

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage, storages
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from PIL import ExifTags, Image

from users.photos import FORMATS, clean_photo

# In the media storage: the last day that --rewrite-on got to the end, so that it runs once.
DONE_FILE = "clean_stored_photos.txt"


def last_day_done():
    """What DONE_FILE says, or an empty text if there is none."""
    try:
        with default_storage.open(DONE_FILE) as note:
            return note.read().decode()
    except FileNotFoundError:
        return ""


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
        parser.add_argument(
            "--rewrite-on",
            metavar="YYYY-MM-DD",
            help=(
                "Like --rewrite, but only if this date is today (TIME_ZONE) and it was not done yet; "
                "otherwise no photo is read"
            ),
        )

    def handle(self, *args, **options):
        day = None
        if options["rewrite_on"] is not None:
            day = self._pending_day(options["rewrite_on"])
            if day is None:
                return

        self.stdout.write(f"Media storage: {default_storage.__class__.__name__} ({settings.MEDIA_URL})")
        try:
            names = [name for name in stored_files() if name != DONE_FILE]
        except FileNotFoundError:  # local disk: the folder appears with the first upload
            names = []

        storage = overwriting_storage() if options["rewrite"] or day else None
        located, unreadable, failed = 0, [], []
        for name in names:
            with default_storage.open(name) as stored:
                photo = ContentFile(stored.read())
            try:
                if not has_location(photo):
                    continue
            except Exception:  # Pillow raises almost anything with a broken file
                unreadable.append(name)
                continue
            located += 1
            # One line per photo as it goes: if the boot runs out of time, its log shows how far this got.
            if not storage:
                self.stdout.write(f"With a location: {name}")
                continue
            try:
                storage.save(name, clean_photo(photo))
                self.stdout.write(f"Stored again without its location: {name}")
            except ValidationError as error:
                failed.append(f"{name}: {' '.join(error.messages)}")
        if day:  # also with failed photos: another boot would find them the same
            storage.save(DONE_FILE, ContentFile(str(day).encode()))

        self._list("Not a JPG, PNG or WEBP photo, or damaged (left as they are)", unreadable)
        self.stdout.write(f"Files: {len(names)}. Photos with a location: {located}.")
        if failed:
            self._list("Could not be stored again", failed)
            raise CommandError(f"Photos that still have a location: {len(failed)}. Replace or delete them by hand.")
        if located and storage:
            self.stdout.write(self.style.SUCCESS("They were stored again without it."))
        elif located:
            self.stdout.write("Nothing was changed. Run it with --rewrite to store them without it.")

    def _pending_day(self, value):
        """The day of --rewrite-on if it is today and it is still to be done. If not, None, and it says why."""
        today = timezone.localdate()
        try:
            day = date.fromisoformat(value.strip())
        except ValueError:
            self.stderr.write(self.style.WARNING(
                f"Ignoring --rewrite-on={value!r}: use YYYY-MM-DD, and today is {today}. No photo was read."
            ))
            return None
        if day != today:
            self.stdout.write(f"--rewrite-on={day} is not today ({today}). No photo was read.")
            return None
        if last_day_done() == str(day):
            self.stdout.write(f"Already done on {day} ({DONE_FILE}). No photo was read.")
            return None
        return day

    def _list(self, title, names):
        if names:
            self.stdout.write(f"{title}:")
            for name in names:
                self.stdout.write(f"  {name}")
