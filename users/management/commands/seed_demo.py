"""
Management command to seed demo data for portfolio showcase.

Creates realistic demo users in Santa Marta, Colombia (1 client, 3 verified
workers and a staff demo admin) with orders, reviews and portfolio items so
the app looks populated on first visit. Prices are in Colombian pesos (COP).
Those five share a public password; the other sample workers and clients
(users/demo_people.py) have none, so nobody logs in as them.

The content adds up as if people had used the app: the price of an order is the
one of its approved hours, and the dates go in order and count back from the day
of the seed. The open orders leave each step for the visitor to try: accept a
request, approve hours, pay, finish the job and review it.

Every run restores the demo accounts (names, contact data, worker profiles,
is_demo flag) and writes only what is different, because the free instance
runs it before it starts every time it wakes up. Orders, hours, reviews, chats
and portfolio photos are created only together with a new demo worker, so
running it on every boot never duplicates content.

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
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from django.contrib.gis.geos import Point
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont

from orders.models import Message, Review, ServiceOrder, WorkHoursLog
from users.demo_people import MARTA, MORE_CLIENTS, MORE_WORKERS, PENDING_WORKERS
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

# Without "joined": its date_joined says when the demo was created (see _reset_requested).
DEMO_CLIENT = {
    "email": DEMO_CLIENT_EMAIL,
    "first_name": "Ana",
    "last_name": "González",
    "phone_number": "+57 300 000 0001",
}

DEMO_ADMIN = {
    "email": DEMO_ADMIN_EMAIL,
    "first_name": "Admin",
    "last_name": "Demo",
    "phone_number": "",
    "joined": 260,
}

CLIENT, WORKER = User.Role.CLIENT, User.Role.WORKER

# The hour of what happens on a day of work: the worker registers the hours, the client approves them, and
# pays or finishes the order, and the review comes at night.
LOGGED_AT, SETTLED_AT, REVIEWED_AT = "17:30", "18:30", "20:00"

# The workers of the login page, the only ones with photos and open orders.
#
# Every number of days counts back from the day of the seed: "joined", "days_ago" of a photo and, in an
# order, "asked", "reviewed" and the first value of each row of "hours", "to_approve" and "chat". The
# client has approved the "hours" and not the ones "to_approve". The price is not here: it comes from them.
WORKERS = [
    {
        "email": "carlos.plomero@findmyworker.com",
        "first_name": "Carlos",
        "last_name": "Ramírez",
        "phone_number": "+57 300 000 0002",
        "joined": 240,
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
                "days_ago": 170,
            },
            {
                "title": "Instalación de calentador solar",
                "description": "Instalación completa de calentador solar de 200 L, incluyendo tuberías de cobre y conexión al sistema existente.",
                "photo": "carlos_calentador_solar.jpg",
                "days_ago": 62,
            },
        ],
        "orders": [
            {
                "asked": 97,
                "description": "Fuga de agua en el baño principal, gotea del tubo bajo el lavamanos.",
                "status": "COMPLETED",
                "hours": [(95, 2.5, "Cambio del sifón y de las conexiones del lavamanos.")],
                "reviewed": 94,
                "review_rating": 5,
                "review_comment": "Excelente trabajo, llegó a tiempo y resolvió el problema rápidamente. Muy recomendado.",
            },
            {
                "asked": 39,
                "description": "Cambio de llave de paso y revisión general de tuberías.",
                "status": "COMPLETED",
                "hours": [(37, 2, "Cambio de la llave de paso y revisión de las tuberías.")],
                "reviewed": 36,
                "review_rating": 5,
                "review_comment": "Muy profesional y honesto con el precio. El trabajo quedó perfecto.",
            },
            # For Ana: approve the hours of the second day.
            {
                "asked": 6,
                "description": "Instalación de ducha nueva en el baño de visitas.",
                "status": "ACCEPTED",
                "hours": [(4, 2, "Cambio de la tubería de la ducha.")],
                "to_approve": [(2, 1.5, "Montaje de la ducha y prueba de fugas.")],
                "chat": [
                    (5, "17:40", CLIENT, "Buenas tardes, Carlos. Compré una ducha nueva para el baño de visitas. ¿Cuánto me cobra por instalarla?"),
                    (5, "17:52", WORKER, "Buenas tardes, señora Ana. Son 35 mil la hora, y eso se va en unas 3 o 4 horas."),
                    (5, "17:58", CLIENT, "Me parece bien. ¿Los materiales los compro yo?"),
                    (5, "18:05", WORKER, "Sí, señora: un tubo de media, dos codos y teflón."),
                    (5, "18:11", CLIENT, "Listo. ¿Puede venir mañana a las 8?"),
                    (5, "18:14", WORKER, "Claro que sí, mañana a las 8 estoy allá."),
                    (4, "17:35", WORKER, "Ya quedó la tubería. Cuando seque el pegante vuelvo y le monto la ducha."),
                    (4, "18:35", CLIENT, "Perfecto, gracias. Ya le aprobé las horas de esta visita."),
                    (2, "17:45", WORKER, "Señora Ana, ya quedó puesta la ducha y no gotea. Le registré las horas para que me las apruebe."),
                ],
            },
            # For Carlos: accept the request or turn it down.
            {
                "client": MARTA,
                "asked": 1,
                "description": "El sanitario del baño principal se queda botando agua y el recibo llegó más alto.",
                "status": "PENDING",
            },
        ],
    },
    {
        "email": "lucia.electricista@findmyworker.com",
        "first_name": "Lucía",
        "last_name": "Mendoza",
        "phone_number": "+57 300 000 0003",
        "joined": 215,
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
                "days_ago": 150,
            },
            {
                "title": "Automatización de iluminación",
                "description": "Instalación de sistema de iluminación inteligente con control por app en sala, cocina y habitaciones.",
                "photo": "lucia_iluminacion.jpg",
                "days_ago": 45,
            },
        ],
        "orders": [
            {
                "asked": 113,
                "description": "Corto en la cocina: se disparan los breakers cuando se enciende el horno.",
                "status": "COMPLETED",
                "hours": [(111, 3.5, "Revisión del circuito de la cocina y línea aparte para el horno.")],
                "reviewed": 110,
                "review_rating": 5,
                "review_comment": "Lucía identificó el problema en minutos. Trabajo limpio y precio justo. 100% recomendada.",
            },
            {
                "asked": 61,
                "description": "Instalación de 4 tomacorrientes adicionales en el estudio.",
                "status": "COMPLETED",
                "hours": [(58, 2.5, "Instalación y prueba de los cuatro tomacorrientes.")],
                "reviewed": 57,
                "review_rating": 4,
                "review_comment": "Buen trabajo, muy puntual. Los tomacorrientes quedaron perfectamente instalados.",
            },
            # For Ana: it is paid, so mark it as finished.
            {
                "asked": 11,
                "description": "Revisión del tablero eléctrico y cambio de breakers que se disparan.",
                "status": "IN_ESCROW",
                "hours": [(8, 3, "Cambio de dos breakers y revisión de las conexiones del tablero.")],
                "chat": [
                    (10, "18:30", CLIENT, "Buenas, Lucía. Se me dispara un breaker casi todos los días. ¿Cuánto cobra por revisar el tablero?"),
                    (10, "18:42", WORKER, "Hola, señora Ana. 40 mil la hora. Si hay que cambiar breakers, se los cobro aparte con la factura."),
                    (10, "18:47", CLIENT, "Está bien. ¿Puede venir pasado mañana a las 9?"),
                    (10, "18:50", WORKER, "Sí, pasado mañana a las 9 estoy en su casa."),
                    (8, "12:10", WORKER, "Ya quedó: eran dos breakers recalentados. Los cambié y marqué cada circuito."),
                    (7, "09:15", CLIENT, "Excelente, no se ha vuelto a disparar. Aprobé las horas y el pago ya quedó en garantía."),
                ],
            },
        ],
    },
    {
        "email": "miguel.pintor@findmyworker.com",
        "first_name": "Miguel",
        "last_name": "Torres",
        "phone_number": "+57 300 000 0004",
        "joined": 190,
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
                "days_ago": 140,
            },
            {
                "title": "Fachada residencial",
                "description": "Pintura exterior de fachada colonial de un piso. Preparación de superficie, sellador y dos manos de pintura elastomérica.",
                "photo": "miguel_fachada.jpg",
                "days_ago": 70,
            },
        ],
        "orders": [
            {
                "asked": 80,
                "description": "Pintar dos habitaciones y el pasillo, paredes y techo. Aproximadamente 60 m².",
                "status": "COMPLETED",
                "hours": [
                    (76, 6, "Resane, lijado y primera mano en las habitaciones."),
                    (75, 6, "Segunda mano, techos y pasillo."),
                ],
                "reviewed": 74,
                "review_rating": 5,
                "review_comment": "El resultado fue increíble, mejor de lo esperado. Miguel es muy detallista y dejó todo limpio al terminar.",
            },
            # For Ana: write the review.
            {
                "asked": 15,
                "description": "Raspar y pintar la pared del patio, que tiene salitre.",
                "status": "COMPLETED",
                "hours": [
                    (12, 3, "Raspado del salitre, sellador y estuco."),
                    (11, 1.5, "Dos manos de pintura."),
                ],
            },
            # For Ana: the hours are approved, so pay.
            {
                "asked": 9,
                "description": "Pintar la fachada de la casa, dos pisos, color blanco hueso.",
                "status": "ACCEPTED",
                "hours": [
                    (7, 7, "Lavado, resane y sellador de la fachada."),
                    (6, 7, "Dos manos de pintura blanco hueso."),
                ],
                "chat": [
                    (8, "19:05", CLIENT, "Buenas noches, Miguel. Es para pintar la fachada de una casa de dos pisos. ¿La pintura la pone usted?"),
                    (8, "19:20", WORKER, "Buenas noches, doña Ana. La pintura la compra usted, y yo llevo rodillos y andamio. Cobro 30 mil la hora."),
                    (8, "19:26", CLIENT, "Listo, ¿y cuánto se demora?"),
                    (8, "19:31", WORKER, "Dos días, si no llueve. Puedo empezar mañana a las 7."),
                    (8, "19:33", CLIENT, "Dale, mañana lo espero."),
                    (6, "17:40", WORKER, "Ya le di la segunda mano y quedó pareja. Las horas de los dos días están registradas."),
                    (6, "18:50", CLIENT, "Quedó linda la casa, gracias. Ya le aprobé las horas y ahora le hago el pago."),
                ],
            },
        ],
    },
]


def demo_logins() -> list:
    """The accounts with the shared password: the ones that the web's login page offers."""
    return [DEMO_CLIENT_EMAIL, DEMO_ADMIN_EMAIL] + [w["email"] for w in WORKERS]


def demo_emails() -> list:
    """Every account the demo seed owns."""
    return demo_logins() + [person["email"] for person in MORE_CLIENTS + MORE_WORKERS + PENDING_WORKERS]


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


def _create_dated(model, rows: list, *dates):
    """
    Create the rows with the dates that they bring.

    auto_now and auto_now_add put the moment of the seed when a row is created, so the dates are
    written again. The hours need bulk_create, without save() or signals: a finished order takes no
    more hours, and the first ones of an accepted order move it to IN_ESCROW, while the demo keeps
    one that is waiting for the payment.
    """
    moments = [[getattr(row, name) for name in dates] for row in rows]
    model.objects.bulk_create(rows)
    for row, values in zip(rows, moments):
        for name, value in zip(dates, values):
            setattr(row, name, value)
    model.objects.bulk_update(rows, dates)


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
            help="Restore the shared demo password on the accounts of the login page",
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
        self._today = timezone.localdate()
        if options["reset"] or self._reset_requested(options["reset_on"]):
            self._reset()

        # All the accounts in one query: on most boots it is the only one.
        self._accounts = {
            user.email: user
            for user in User.objects.filter(email__in=demo_emails()).select_related("worker_profile")
        }
        clients = {data["email"]: self._seed_account(data, User.Role.CLIENT) for data in [DEMO_CLIENT, *MORE_CLIENTS]}
        for data in WORKERS + MORE_WORKERS + PENDING_WORKERS:
            self._seed_worker(data, clients)
        # Staff account for the public admin dashboard demo. The API's admin
        # endpoints require is_staff; it is never a superuser, and the Django
        # admin site rejects demo accounts (see users/admin.py).
        self._seed_account(DEMO_ADMIN, User.Role.ADMIN, is_staff=True, is_superuser=False)

        if options["reset_passwords"]:
            self._reset_passwords()

        self.stdout.write(self.style.SUCCESS(
            "\nDemo seed complete.\n"
            f"  Client login : {DEMO_CLIENT_EMAIL} / {DEMO_PASSWORD}\n"
            "  Workers      : carlos, lucia, miguel @findmyworker.com / Demo1234!\n"
            f"  Admin (demo) : {DEMO_ADMIN_EMAIL} / {DEMO_PASSWORD} (staff, not superuser)\n"
            f"  No login     : {len(MORE_WORKERS)} more workers, {len(PENDING_WORKERS)} to verify "
            f"and {len(MORE_CLIENTS)} more clients\n"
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
        for user in User.objects.filter(email__in=demo_logins()):
            user.set_password(DEMO_PASSWORD)
            user.save(update_fields=["password"])
        self.stdout.write("Demo passwords restored.")

    def _day(self, days_ago: int) -> date:
        return self._today - timedelta(days=days_ago)

    def _at(self, days_ago: int, clock: str = "08:00") -> datetime:
        """
        That time of that day, in TIME_ZONE. The free instance boots at any time, so the content is
        never from the same day: with hours counted from now, half of it could be in the future.
        """
        return timezone.make_aware(datetime.combine(self._day(days_ago), time.fromisoformat(clock)))

    def _seed_account(self, data: dict, role: str, **flags) -> User:
        """The account, new if it is missing, with its public data put back: visitors can edit it."""
        values = {
            "first_name": data["first_name"],
            "last_name": data["last_name"],
            "phone_number": data["phone_number"],
            **DEMO_LOCATION_FIELDS,
            "is_demo": True,
            **flags,
        }
        user = self._accounts.get(data["email"])
        if user is not None:
            self._put_back(user, values)
            return user
        user = User(email=data["email"], role=role, **values)
        if user.email in demo_logins():
            user.set_password(DEMO_PASSWORD)
        else:
            user.set_unusable_password()
        user.save()
        if "joined" in data:
            User.objects.filter(pk=user.pk).update(date_joined=self._at(data["joined"]))
        self.stdout.write(f"Created {role.lower()}: {user.email}")
        return user

    def _put_back(self, row, values: dict):
        """Write the fields that are different, and nothing if none is."""
        changed = [name for name, value in values.items() if getattr(row, name) != value]
        for name in changed:
            setattr(row, name, values[name])
        if changed:
            row.save(update_fields=changed)

    def _seed_worker(self, data: dict, clients: dict):
        if data["email"] in self._accounts:
            self._restore_profile(self._seed_account(data, User.Role.WORKER), data)
            return
        # Content only comes with a new demo worker (or after --reset), so a
        # change in the lists never duplicates orders or photos on boot. All of
        # it or nothing: a boot that runs out of time halfway must not leave a
        # worker without their reviews.
        with transaction.atomic():
            user = self._seed_account(data, User.Role.WORKER)
            profile = self._restore_profile(user, data)
            self._create_portfolio(profile, data)
            self._create_orders(clients, user, profile, data)

    def _restore_profile(self, user: User, data: dict) -> WorkerProfile:
        # Creating a WORKER fires a post_save signal that already makes an empty
        # WorkerProfile. The rating is not here: it comes from the reviews.
        profile = getattr(user, "worker_profile", None) or WorkerProfile.objects.create(user=user)
        self._put_back(profile, {
            "profession": data["profession"],
            "bio": data["bio"],
            "years_experience": data["years_experience"],
            "hourly_rate": data["hourly_rate"],
            "location": Point(*data["location"], srid=4326),
            # The ones to verify go back to it if a visitor approved them.
            "is_verified": data.get("is_verified", True),
        })
        return profile

    def _create_portfolio(self, profile: WorkerProfile, data: dict):
        for portfolio_data in data.get("portfolio", []):
            if not PortfolioItem.objects.filter(worker=profile, title=portfolio_data["title"]).exists():
                item = PortfolioItem(
                    worker=profile,
                    title=portfolio_data["title"],
                    description=portfolio_data["description"],
                    is_external_work=True,
                )
                img_content = _portfolio_photo(portfolio_data, data["color"])
                item.image.save("demo.jpg", img_content, save=True)
                PortfolioItem.objects.filter(pk=item.pk).update(created_at=self._at(portfolio_data["days_ago"]))

    def _create_orders(self, clients: dict, user: User, profile: WorkerProfile, data: dict):
        for order_data in data["orders"]:
            client = clients[order_data.get("client", DEMO_CLIENT_EMAIL)]
            accepted = order_data["status"] != ServiceOrder.Status.PENDING
            order = ServiceOrder.objects.create(
                client=client,
                worker=profile,
                description=order_data["description"],
                status=order_data["status"],
                # Frozen when the worker accepts the order, as in ServiceOrderStatusSerializer.
                hourly_rate_snapshot=profile.hourly_rate if accepted else None,
            )
            hours, to_approve = order_data.get("hours", []), order_data.get("to_approve", [])
            self._create_hours(order, hours, approved=True)
            self._create_hours(order, to_approve, approved=False)
            self._create_chat(order, {CLIENT: client, WORKER: user}, order_data.get("chat", []))

            if "reviewed" in order_data:
                review = Review.objects.create(
                    service_order=order,
                    rating=order_data["review_rating"],
                    comment=order_data["review_comment"],
                )
                Review.objects.filter(pk=review.pk).update(created_at=self._at(order_data["reviewed"], REVIEWED_AT))

            asked_at = self._at(order_data["asked"])
            last_day = min((row[0] for row in hours + to_approve), default=None)
            ServiceOrder.objects.filter(pk=order.pk).update(
                agreed_price=order.calculate_total_price() if accepted else None,
                created_at=asked_at,
                updated_at=asked_at if last_day is None else self._at(last_day, SETTLED_AT),
            )

    def _create_hours(self, order: ServiceOrder, rows: list, approved: bool):
        _create_dated(WorkHoursLog, [
            WorkHoursLog(
                service_order=order,
                date=self._day(days_ago),
                hours=Decimal(hours),
                description=description,
                approved_by_client=approved,
                created_at=self._at(days_ago, LOGGED_AT),
                updated_at=self._at(days_ago, SETTLED_AT if approved else LOGGED_AT),
            )
            for days_ago, hours, description in rows
        ], "created_at", "updated_at")

    def _create_chat(self, order: ServiceOrder, people: dict, rows: list):
        """The last message stays unread, so the chat badge of whoever receives it has something to show."""
        _create_dated(Message, [
            Message(
                service_order=order,
                sender=people[role],
                content=content,
                is_read=number < len(rows),
                timestamp=self._at(days_ago, clock),
            )
            for number, (days_ago, clock, role, content) in enumerate(rows, start=1)
        ], "timestamp")
