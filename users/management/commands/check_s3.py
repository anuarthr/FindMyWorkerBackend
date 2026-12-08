"""
Management command to verify the media storage is configured and reachable.

Usage:
    python manage.py check_s3

Performs a full round-trip against the *default* (media) storage backend:
write -> read back -> build the public URL -> fetch it without credentials, as
a browser loads an image -> delete. Also prints the resolved storage/config so
misconfigurations are obvious. The boot (entrypoint.sh) runs it best-effort,
because Render's free plan has no shell: its log is where the result shows up.
"""

import urllib.error
import urllib.request
import uuid

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage, storages
from django.core.management.base import BaseCommand, CommandError

PUBLIC_URL_TIMEOUT = 10  # seconds


class Command(BaseCommand):
    help = "Verify that the media storage (S3-compatible bucket or local disk) works end-to-end."

    def add_arguments(self, parser):
        parser.add_argument(
            "--keep",
            action="store_true",
            help="Do not delete the test file after the check.",
        )

    def handle(self, *args, **options):
        use_s3 = getattr(settings, "USE_S3", False)
        backend = default_storage.__class__.__name__

        self.stdout.write(self.style.MIGRATE_HEADING("Storage configuration"))
        self.stdout.write(f"  USE_S3            = {use_s3}")
        self.stdout.write(f"  default backend   = {backend}")
        self.stdout.write(f"  MEDIA_URL         = {settings.MEDIA_URL}")
        self.stdout.write(f"  STATIC_URL        = {settings.STATIC_URL}")

        if use_s3:
            bucket = getattr(settings, "AWS_STORAGE_BUCKET_NAME", None)
            endpoint = getattr(settings, "AWS_S3_ENDPOINT_URL", None)
            self.stdout.write(f"  bucket            = {bucket}")
            self.stdout.write(f"  region            = {getattr(settings, 'AWS_S3_REGION_NAME', None)}")
            self.stdout.write(f"  endpoint          = {endpoint or 'AWS S3'}")
            self.stdout.write(f"  public domain     = {getattr(settings, 'AWS_S3_CUSTOM_DOMAIN', None)}")
            if not all([bucket, getattr(settings, "AWS_ACCESS_KEY_ID", None),
                        getattr(settings, "AWS_SECRET_ACCESS_KEY", None)]):
                raise CommandError(
                    "USE_S3 is True but the bucket or its keys are not fully set. "
                    "Check AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY and "
                    "AWS_STORAGE_BUCKET_NAME."
                )
        else:
            self.stdout.write(
                self.style.WARNING(
                    "  USE_S3 is False -> testing local filesystem storage. "
                    "Set USE_S3=True to validate the real bucket."
                )
            )

        # Named like an upload: through generate_filename and with an accent, as
        # many Spanish file names have, so the check also covers the bucket's
        # rules for names (Supabase rejects keys that are not ASCII).
        test_name = default_storage.generate_filename(f"_s3_healthcheck/{uuid.uuid4().hex}_año.txt")
        payload = b"findmyworker s3 healthcheck"

        self.stdout.write(self.style.MIGRATE_HEADING("\nRound-trip test"))
        saved_name = None
        try:
            saved_name = default_storage.save(test_name, ContentFile(payload))
            self.stdout.write(self.style.SUCCESS(f"  write OK -> {saved_name}"))

            with default_storage.open(saved_name) as fh:
                read_back = fh.read()
            if read_back != payload:
                raise CommandError("Read-back content does not match what was written.")
            self.stdout.write(self.style.SUCCESS("  read  OK -> content matches"))

            url = default_storage.url(saved_name)
            self.stdout.write(self.style.SUCCESS(f"  url   OK -> {url}"))
            self._check_public_url(url, payload)
        except CommandError:
            raise
        except Exception as exc:
            raise CommandError(f"Storage round-trip failed: {exc!r}")
        finally:
            if saved_name:
                self._clean_up(saved_name, keep=options["keep"])

        try:
            static_backend = storages["staticfiles"].__class__.__name__
            self.stdout.write(f"\n  staticfiles backend = {static_backend}")
        except Exception as exc:  # noqa: BLE001
            self.stdout.write(self.style.WARNING(f"  staticfiles backend check skipped: {exc!r}"))

        self.stdout.write(self.style.SUCCESS("\n✓ Storage is working."))

    def _check_public_url(self, url, payload):
        """Fetch the file without credentials: a private bucket fails here."""
        if not url.startswith(("https://", "http://")):
            self.stdout.write("  public URL check skipped (relative URL, served by Django)")
            return
        try:
            with urllib.request.urlopen(url, timeout=PUBLIC_URL_TIMEOUT) as response:
                served = response.read()
        except urllib.error.HTTPError as exc:
            raise CommandError(
                f"The public URL answered HTTP {exc.code}, so browsers cannot load the "
                "images. Is the bucket public?"
            ) from exc
        if served != payload:
            raise CommandError("The public URL served different content than was written.")
        self.stdout.write(self.style.SUCCESS("  public OK -> readable without credentials"))

    def _clean_up(self, name, keep):
        if keep:
            self.stdout.write(self.style.WARNING("  delete skipped (--keep)"))
            return
        try:
            default_storage.delete(name)
        except Exception as exc:  # noqa: BLE001 - the check's own result matters more
            self.stdout.write(self.style.WARNING(f"  delete failed: {exc!r}"))
            return
        self.stdout.write(self.style.SUCCESS("  delete OK"))
