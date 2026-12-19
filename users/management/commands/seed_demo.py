"""
Management command to seed demo data for portfolio showcase.

Creates realistic demo users in Santa Marta, Colombia (1 client, 3 verified
workers and a staff demo admin) with orders, reviews and portfolio items so
the app looks populated on first visit. Prices are in Colombian pesos (COP).

Every run restores the demo accounts (names, contact data, worker profiles,
is_demo flag). Orders, reviews, chats and portfolio photos are created only
together with a new demo worker, so running it on every boot never
duplicates content.

Usage:
    python manage.py seed_demo
    python manage.py seed_demo --reset            # Delete demo data and seed it again
    python manage.py seed_demo --reset-passwords  # Restore the shared demo password
    python manage.py seed_demo --reset-on YYYY-MM-DD  # Reset once on that day
    python manage.py seed_demo --reset-on YYYY-MM-DDTHH:MM  # Reset once after that time

The entrypoint passes SEED_DEMO_RESET to --reset-on, so hosts without a shell
(Render's free plan) can trigger a one-off reset: set it to today's date and
redeploy. The reset runs only on that day and only while the demo data is older
than the requested moment (midnight for a date alone), so it happens once: the
free plan runs this command every time the instance wakes up, and a forgotten
variable must not wipe the demo, and slow the wake-up, on every boot. A time
allows a second reset on the same day.
"""

import io
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from django.contrib.gis.geos import Point
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont

from orders.models import Message, Review, ServiceOrder
from users.models import PortfolioItem, User, WorkerProfile

# 800x600 photos from Pexels for the demo portfolios (credits in CREDITS.md there).
DEMO_PHOTOS_DIR = Path(__file__).resolve().parents[2] / "demo_photos"

DEMO_CLIENT_EMAIL = "demo_cliente@findmyworker.com"
DEMO_ADMIN_EMAIL = "demo_admin@findmyworker.com"
DEMO_PASSWORD = "Demo1234!"

# Contact data shared by every demo account (placeholder phone numbers).
DEMO_LOCATION_FIELDS = {
    "city": "Santa Marta",
    "state": "Magdalena",
    "country": "Colombia",
}

DEMO_CLIENT = {
    "first_name": "Ana",
    "last_name": "González",
    "phone_number": "+57 300 000 0001",
}

WORKERS = [
    {
        "email": "carlos.plomero@findmyworker.com",
        "first_name": "Carlos",
        "last_name": "Ramírez",
        "phone_number": "+57 300 000 0002",
        "profession": "PLUMBER",
        "bio": (
            "Plomero con 8 años de experiencia en instalaciones residenciales "
            "y comerciales en Santa Marta. Especializado en detección de fugas, "
            "instalación de tuberías y reparación de calentadores de agua."
        ),
        "years_experience": 8,
        "hourly_rate": Decimal("35000.00"),
        # (longitude, latitude), a few blocks from the city centre
        "location": (-74.2005, 11.2435),
        "color": (41, 128, 185),
        "portfolio": [
            {
                "title": "Reparación de fuga en cocina",
                "description": "Detección y reparación de fuga oculta bajo el lavaplatos. Se reemplazaron las conexiones y se verificó la presión del sistema.",
                "photo": "carlos_fuga_cocina.jpg",
            },
            {
                "title": "Instalación de calentador solar",
                "description": "Instalación completa de calentador solar de 200 L, incluyendo tuberías de cobre y conexión al sistema existente.",
                "photo": "carlos_calentador_solar.jpg",
            },
        ],
        "orders": [
            {
                "description": "Fuga de agua en el baño principal, gotea del tubo bajo el lavamanos.",
                "status": "COMPLETED",
                "agreed_price": Decimal("80000.00"),
                "review_rating": 5,
                "review_comment": "Excelente trabajo, llegó a tiempo y resolvió el problema rápidamente. Muy recomendado.",
            },
            {
                "description": "Cambio de llave de paso y revisión general de tuberías.",
                "status": "COMPLETED",
                "agreed_price": Decimal("60000.00"),
                "review_rating": 5,
                "review_comment": "Muy profesional y honesto con el precio. El trabajo quedó perfecto.",
            },
            {
                "description": "Instalación de ducha nueva en el baño de visitas.",
                "status": "ACCEPTED",
                "agreed_price": Decimal("120000.00"),
            },
        ],
    },
    {
        "email": "lucia.electricista@findmyworker.com",
        "first_name": "Lucía",
        "last_name": "Mendoza",
        "phone_number": "+57 300 000 0003",
        "profession": "ELECTRICIAN",
        "bio": (
            "Electricista certificada con 6 años de experiencia. "
            "Instalaciones eléctricas residenciales, tableros de distribución, "
            "iluminación LED y automatización del hogar. Trabajo con garantía."
        ),
        "years_experience": 6,
        "hourly_rate": Decimal("40000.00"),
        "location": (-74.1880, 11.2290),
        "color": (231, 76, 60),
        "portfolio": [
            {
                "title": "Instalación de panel solar doméstico",
                "description": "Instalación eléctrica completa para sistema fotovoltaico de 3 kW. Incluye tablero de distribución y medidor bidireccional.",
                "photo": "lucia_panel_solar.jpg",
            },
            {
                "title": "Automatización de iluminación",
                "description": "Instalación de sistema de iluminación inteligente con control por app en sala, cocina y habitaciones.",
                "photo": "lucia_iluminacion.jpg",
            },
        ],
        "orders": [
            {
                "description": "Corto en la cocina: se disparan los breakers cuando se enciende el horno.",
                "status": "COMPLETED",
                "agreed_price": Decimal("150000.00"),
                "review_rating": 5,
                "review_comment": "Lucía identificó el problema en minutos. Trabajo limpio y precio justo. 100% recomendada.",
            },
            {
                "description": "Instalación de 4 tomacorrientes adicionales en el estudio.",
                "status": "COMPLETED",
                "agreed_price": Decimal("90000.00"),
                "review_rating": 4,
                "review_comment": "Buen trabajo, muy puntual. Los tomacorrientes quedaron perfectamente instalados.",
            },
            {
                "description": "Revisión del tablero eléctrico y cambio de breakers que se disparan.",
                "status": "IN_ESCROW",
                "agreed_price": Decimal("110000.00"),
            },
        ],
    },
    {
        "email": "miguel.pintor@findmyworker.com",
        "first_name": "Miguel",
        "last_name": "Torres",
        "phone_number": "+57 300 000 0004",
        "profession": "PAINTER",
        "bio": (
            "Pintor profesional con 12 años de experiencia en pintura "
            "residencial y comercial. Especializado en acabados finos, "
            "texturizados, murales y pintura epóxica para pisos."
        ),
        "years_experience": 12,
        "hourly_rate": Decimal("30000.00"),
        "location": (-74.2100, 11.2210),
        "color": (39, 174, 96),
        "portfolio": [
            {
                "title": "Remodelación de sala comedor",
                "description": "Pintura completa de sala comedor con técnica de esponjado y acento de color en la pared principal. Área de 45 m².",
                "photo": "miguel_sala_comedor.jpg",
            },
            {
                "title": "Fachada residencial",
                "description": "Pintura exterior de fachada colonial de un piso. Preparación de superficie, sellador y dos manos de pintura elastomérica.",
                "photo": "miguel_fachada.jpg",
            },
        ],
        "orders": [
            {
                "description": "Pintar dos habitaciones y el pasillo, paredes y techo. Aproximadamente 60 m².",
                "status": "COMPLETED",
                "agreed_price": Decimal("350000.00"),
                "review_rating": 5,
                "review_comment": "El resultado fue increíble, mejor de lo esperado. Miguel es muy detallista y dejó todo limpio al terminar.",
            },
            {
                "description": "Pintar la fachada de la casa, dos pisos, color blanco hueso.",
                "status": "ACCEPTED",
                "agreed_price": Decimal("420000.00"),
            },
        ],
    },
]


def demo_emails() -> list:
    """Every account the demo seed owns."""
    return [DEMO_CLIENT_EMAIL, DEMO_ADMIN_EMAIL] + [w["email"] for w in WORKERS]


# Darkest point of the gradient, at the bottom edge (0 transparent, 255 opaque).
PLACEHOLDER_GRADIENT_ALPHA = 90
# Opacity of the band behind the title, dark enough for white text on any colour.
PLACEHOLDER_BAND_ALPHA = 150
PLACEHOLDER_FONT_SIZE = 32
# DejaVu Sans (fonts-dejavu-core in the Dockerfile) has the Spanish accents.
# Pillow's built-in font, the fallback, draws "á" or "ó" as an empty box.
PLACEHOLDER_FONT_FILE = "DejaVuSans-Bold.ttf"


def _placeholder_font(size: int):
    try:
        return ImageFont.truetype(PLACEHOLDER_FONT_FILE, size)
    except OSError:
        return ImageFont.load_default(size=size)


def _make_placeholder_image(label: str, color: tuple, size=(800, 600)) -> ContentFile:
    """A portfolio photo stand-in: the worker's colour, a soft gradient and the title.

    The gradient and the band are drawn on a transparent RGBA layer and then
    composited. Drawing them straight on an RGB image, as this function used
    to, drops the alpha: every line came out opaque black, and so did the photo.
    """
    width, height = size
    base = Image.new("RGBA", size, color=(*color, 255))
    overlay = Image.new("RGBA", size, color=(0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # The colour stays as it is at the top and darkens towards the title.
    for y in range(height):
        alpha = round(PLACEHOLDER_GRADIENT_ALPHA * y / (height - 1))
        draw.line([(0, y), (width, y)], fill=(0, 0, 0, alpha))

    band = (40, height - 110, width - 40, height - 30)
    draw.rounded_rectangle(band, radius=12, fill=(0, 0, 0, PLACEHOLDER_BAND_ALPHA))

    # Shrink the font if a long title would not fit in the band.
    max_text_width = band[2] - band[0] - 48
    font_size = PLACEHOLDER_FONT_SIZE
    font = _placeholder_font(font_size)
    while font_size > 14 and draw.textlength(label, font=font) > max_text_width:
        font_size -= 2
        font = _placeholder_font(font_size)
    band_middle = (band[1] + band[3]) / 2
    draw.text((band[0] + 24, band_middle), label, font=font, fill=(255, 255, 255, 255), anchor="lm")

    img = Image.alpha_composite(base, overlay).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    buf.seek(0)
    return ContentFile(buf.read())


def _portfolio_photo(item: dict, color: tuple) -> ContentFile:
    """The item's photo from users/demo_photos, or a placeholder if it is missing."""
    name = item.get("photo")
    if name:
        path = DEMO_PHOTOS_DIR / name
        if path.is_file():
            return ContentFile(path.read_bytes())
    return _make_placeholder_image(item["title"], color)


class Command(BaseCommand):
    help = "Seed demo data for portfolio showcase"

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Delete existing demo users and their data before seeding",
        )
        parser.add_argument(
            "--reset-passwords",
            action="store_true",
            help="Restore the shared demo password on every demo account",
        )
        parser.add_argument(
            "--reset-on",
            metavar="YYYY-MM-DD[THH:MM]",
            default="",
            help=(
                "Reset once: only if this date is today (TIME_ZONE), the time has come "
                "and the demo data is older than it; otherwise it is ignored"
            ),
        )

    def handle(self, *args, **options):
        if options["reset"] or self._reset_requested(options["reset_on"]):
            self._reset()

        client = self._get_or_create_client()
        for worker_data in WORKERS:
            self._create_worker(client, worker_data)
        self._get_or_create_demo_admin()

        # Accounts seeded before is_demo existed get the flag here, so the
        # demo guards also cover them.
        User.objects.filter(email__in=demo_emails()).update(is_demo=True)

        if options["reset_passwords"]:
            self._reset_passwords()

        self.stdout.write(self.style.SUCCESS(
            "\nDemo seed complete.\n"
            f"  Client login : {DEMO_CLIENT_EMAIL} / {DEMO_PASSWORD}\n"
            "  Workers      : carlos, lucia, miguel @findmyworker.com / Demo1234!\n"
            f"  Admin (demo) : {DEMO_ADMIN_EMAIL} / {DEMO_PASSWORD} (staff, not superuser)\n"
        ))

    def _reset_requested(self, value: str) -> bool:
        """
        True when --reset-on asks for a reset that has not happened yet.

        The value is a date (its midnight) or a date and time, in TIME_ZONE. It
        asks for a reset only on that day, once that moment has come, and only
        while the demo data is older than it: the reset recreates the demo
        client, so its date_joined says when the data was last created. Empty,
        bad, past-day and future values say no.
        """
        value = (value or "").strip()
        if not value:
            return False
        try:
            requested = datetime.fromisoformat(value)
        except ValueError:
            self.stderr.write(self.style.WARNING(
                f"Ignoring --reset-on={value!r}: use YYYY-MM-DD or YYYY-MM-DDTHH:MM. Demo data kept."
            ))
            return False
        if timezone.is_naive(requested):
            requested = timezone.make_aware(requested)
        if timezone.localdate(requested) != timezone.localdate():
            self.stdout.write(f"--reset-on={value} is not today; demo data kept.")
            return False
        if requested > timezone.now():
            self.stdout.write(f"--reset-on={value} has not come yet; demo data kept.")
            return False
        created = (
            User.objects.filter(email=DEMO_CLIENT_EMAIL)
            .values_list("date_joined", flat=True)
            .first()
        )
        if created is not None and created >= requested:
            self.stdout.write(
                f"Demo data created at {timezone.localtime(created):%Y-%m-%d %H:%M}, "
                f"after --reset-on={value}; demo data kept."
            )
            return False
        return True

    def _reset(self):
        deleted, _ = User.objects.filter(email__in=demo_emails()).delete()
        self.stdout.write(f"Deleted {deleted} existing demo records.")

    def _reset_passwords(self):
        for user in User.objects.filter(email__in=demo_emails()):
            user.set_password(DEMO_PASSWORD)
            user.save(update_fields=["password"])
        self.stdout.write("Demo passwords restored.")

    def _restore_account(self, user, **fields):
        """Put the demo account's public data back: visitors can edit it."""
        values = {**DEMO_LOCATION_FIELDS, **fields}
        for name, value in values.items():
            setattr(user, name, value)
        user.save(update_fields=list(values))

    def _get_or_create_client(self):
        user, created = User.objects.get_or_create(
            email=DEMO_CLIENT_EMAIL,
            defaults={
                "role": User.Role.CLIENT,
                "is_active": True,
                "is_demo": True,
            },
        )
        if created:
            user.set_password(DEMO_PASSWORD)
            user.save()
            self.stdout.write(f"Created client: {user.email}")
        self._restore_account(user, **DEMO_CLIENT)
        return user

    def _get_or_create_demo_admin(self):
        """
        Staff account for the public admin dashboard demo.

        The API's admin endpoints require is_staff; it is never a superuser,
        and the Django admin site rejects demo accounts (see users/admin.py).
        """
        user, created = User.objects.get_or_create(
            email=DEMO_ADMIN_EMAIL,
            defaults={
                "role": User.Role.ADMIN,
                "is_staff": True,
                "is_superuser": False,
                "is_active": True,
                "is_demo": True,
            },
        )
        if created:
            user.set_password(DEMO_PASSWORD)
            user.save()
            self.stdout.write(f"Created demo admin: {user.email}")
        elif user.is_superuser or not user.is_staff:
            User.objects.filter(pk=user.pk).update(is_superuser=False, is_staff=True)
        self._restore_account(user, first_name="Admin", last_name="Demo", phone_number="")
        return user

    def _create_worker(self, client: User, data: dict):
        user, created = User.objects.get_or_create(
            email=data["email"],
            defaults={
                "role": User.Role.WORKER,
                "is_active": True,
                "is_demo": True,
            },
        )
        if created:
            user.set_password(DEMO_PASSWORD)
            user.save()
        self._restore_account(
            user,
            first_name=data["first_name"],
            last_name=data["last_name"],
            phone_number=data["phone_number"],
        )

        # Creating a WORKER fires a post_save signal that already makes an empty
        # WorkerProfile, so get_or_create(defaults=...) used to skip the demo
        # data and leave the profile unverified, without bio, rate or location.
        # Apply the demo profile explicitly; the rating comes from the reviews.
        profile, _ = WorkerProfile.objects.get_or_create(user=user)
        profile.profession = data["profession"]
        profile.bio = data["bio"]
        profile.years_experience = data["years_experience"]
        profile.hourly_rate = data["hourly_rate"]
        profile.location = Point(*data["location"], srid=4326)
        profile.is_verified = True
        profile.save(update_fields=[
            "profession", "bio", "years_experience", "hourly_rate", "location", "is_verified",
        ])

        # Content only comes with a new demo worker (or after --reset), so a
        # change in this file never duplicates orders or photos on boot.
        if created:
            self._create_portfolio(user, profile, data)
            self._create_orders(client, user, profile, data)

        self.stdout.write(f"Seeded worker: {user.email}")

    def _create_portfolio(self, user: User, profile: WorkerProfile, data: dict):
        for portfolio_data in data.get("portfolio", []):
            if not PortfolioItem.objects.filter(worker=profile, title=portfolio_data["title"]).exists():
                item = PortfolioItem(
                    worker=profile,
                    title=portfolio_data["title"],
                    description=portfolio_data["description"],
                    is_external_work=True,
                )
                img_content = _portfolio_photo(portfolio_data, data["color"])
                item.image.save(
                    f"demo_{user.first_name.lower()}_{PortfolioItem.objects.filter(worker=profile).count()}.jpg",
                    img_content,
                    save=True,
                )

    def _create_orders(self, client: User, user: User, profile: WorkerProfile, data: dict):
        for order_data in data.get("orders", []):
            order, order_created = ServiceOrder.objects.get_or_create(
                client=client,
                worker=profile,
                description=order_data["description"],
                defaults={
                    "status": order_data["status"],
                    "agreed_price": order_data.get("agreed_price"),
                },
            )

            if order_created and order_data.get("review_rating"):
                Review.objects.get_or_create(
                    service_order=order,
                    defaults={
                        "rating": order_data["review_rating"],
                        "comment": order_data.get("review_comment", ""),
                    },
                )

            if order_created and order_data["status"] in ("ACCEPTED", "IN_ESCROW"):
                Message.objects.create(
                    service_order=order,
                    sender=client,
                    content="Hola, ¿cuándo podría venir a revisar el trabajo?",
                )
                # Worker reply stays unread for the client, so the chat unread
                # badge has something to show in the demo.
                Message.objects.create(
                    service_order=order,
                    sender=user,
                    content="Buenos días, puedo ir mañana en la mañana entre 9 y 11. ¿Le queda bien?",
                )
