"""
The people of the public demo that nobody logs in as: eleven workers and the four clients who hired them.

The three workers of the login page (seed_demo.WORKERS) are one per trade, so the search and the
assistant had nobody to compare. With these there are at least two per trade, and they differ in what
a client asks about: the zone, the price, the experience and what the reviews say of punctuality,
cleanliness, manners and honesty. Some reviews complain on purpose.

All of them are invented, and their accounts carry is_demo, which the API shows (UserSerializer).
"""

from decimal import Decimal

MORE_CLIENTS = [
    {
        "email": "marta.cliente@findmyworker.com",
        "first_name": "Marta",
        "last_name": "Ríos",
        "phone_number": "+57 300 000 0016",
    },
    {
        "email": "julian.cliente@findmyworker.com",
        "first_name": "Julián",
        "last_name": "Ortega",
        "phone_number": "+57 300 000 0017",
    },
    {
        "email": "paola.cliente@findmyworker.com",
        "first_name": "Paola",
        "last_name": "Mejía",
        "phone_number": "+57 300 000 0018",
    },
    {
        "email": "hernan.cliente@findmyworker.com",
        "first_name": "Hernán",
        "last_name": "Silva",
        "phone_number": "+57 300 000 0019",
    },
]

MARTA, JULIAN, PAOLA, HERNAN = (client["email"] for client in MORE_CLIENTS)


def _job(client: str, days_ago: int, price: int, description: str, rating: int, comment: str) -> dict:
    """A finished order and its review, both from that many days before the demo was created."""
    return {
        "client": client,
        "days_ago": days_ago,
        "description": description,
        "status": "COMPLETED",
        "agreed_price": Decimal(price),
        "review_rating": rating,
        "review_comment": comment,
    }


# The locations are (longitude, latitude), near the zones of mcp_server/zones.py.
MORE_WORKERS = [
    {
        "email": "jorge.plomero@findmyworker.com",
        "first_name": "Jorge",
        "last_name": "Díaz",
        "phone_number": "+57 300 000 0005",
        "profession": "PLUMBER",
        "bio": (
            "Plomero de Gaira. Arreglo fugas, cambio llaves, sanitarios y lavamanos, "
            "y destapo cañerías en casas y apartamentos. Trabajo también los sábados."
        ),
        "years_experience": 4,
        "hourly_rate": Decimal("28000.00"),
        "location": (-74.2238, 11.1929),
        "orders": [
            _job(
                MARTA, 20, 55_000, "La llave del lavaplatos gotea todo el día.", 4,
                "Arregló la llave y cobró lo que dijo, pero llegó casi dos horas tarde.",
            ),
            _job(
                JULIAN, 48, 70_000, "Destapar la cañería del patio, el agua se devuelve.", 5,
                "Muy amable y dejó el patio limpio. La cañería no se ha vuelto a tapar.",
            ),
            _job(
                PAOLA, 95, 90_000, "Instalar un sanitario nuevo en el baño de arriba.", 3,
                "El sanitario quedó bien instalado. Me tocó esperarlo toda la mañana porque no avisó.",
            ),
        ],
    },
    {
        "email": "andres.plomero@findmyworker.com",
        "first_name": "Andrés",
        "last_name": "Herrera",
        "phone_number": "+57 300 000 0006",
        "profession": "PLUMBER",
        "bio": (
            "Plomero con 15 años de oficio. Atiendo emergencias de agua de día y de noche: "
            "tubos rotos, inundaciones, motobombas y tanques elevados. Reviso la presión antes de irme."
        ),
        "years_experience": 15,
        "hourly_rate": Decimal("45000.00"),
        "location": (-74.1650, 11.2335),
        "orders": [
            _job(
                HERNAN, 9, 160_000, "Se rompió un tubo en el patio y se está entrando el agua a la casa.", 5,
                "Eran las once de la noche y llegó a la hora que dijo. Cerró el paso y cambió el tubo.",
            ),
            _job(
                PAOLA, 40, 140_000, "La motobomba prende pero no sube agua al tanque.", 5,
                "Cumplido con la cita y explicó todo con paciencia. El agua ya sube con fuerza.",
            ),
            _job(
                JULIAN, 120, 380_000, "Cambiar la tubería vieja del baño principal.", 4,
                "Trabaja muy bien y llegó a tiempo todos los días, pero dejó mezcla regada y me tocó limpiar.",
            ),
        ],
    },
    {
        "email": "edgar.electricista@findmyworker.com",
        "first_name": "Édgar",
        "last_name": "Molina",
        "phone_number": "+57 300 000 0007",
        "profession": "ELECTRICIAN",
        "bio": (
            "Electricista de casas y apartamentos en el sur de Santa Marta. Tomas, lámparas, "
            "ventiladores de techo, cortos y revisión del consumo cuando el recibo de la luz llega muy alto."
        ),
        "years_experience": 10,
        "hourly_rate": Decimal("32000.00"),
        "location": (-74.2280, 11.1690),
        "orders": [
            _job(
                MARTA, 15, 120_000, "Instalar tres ventiladores de techo.", 5,
                "Muy respetuoso. Los ventiladores quedaron firmes y no hacen ruido.",
            ),
            _job(
                HERNAN, 60, 80_000, "El recibo de la luz subió al doble y no sé por qué.", 4,
                "Encontró que la nevera estaba gastando de más y me mostró las cuentas claras. Llegó tarde, eso sí.",
            ),
        ],
    },
    {
        "email": "patricia.electricista@findmyworker.com",
        "first_name": "Patricia",
        "last_name": "Vargas",
        "phone_number": "+57 300 000 0008",
        "profession": "ELECTRICIAN",
        "bio": (
            "Técnica electricista. Tableros, acometidas, puesta a tierra e instalaciones nuevas "
            "según el RETIE. Trabajo en viviendas, locales y conjuntos."
        ),
        "years_experience": 9,
        "hourly_rate": Decimal("48000.00"),
        "location": (-74.2245, 11.2065),
        "orders": [
            _job(
                PAOLA, 7, 420_000, "Cambiar el tablero viejo por uno con breakers nuevos.", 5,
                "Puntual las dos visitas. Dejó todo limpio y cada breaker marcado.",
            ),
            _job(
                JULIAN, 33, 900_000, "Hacer la instalación eléctrica de un local pequeño.", 5,
                "Respetó la cotización y entregó en la fecha.",
            ),
            _job(
                MARTA, 88, 180_000, "Ponerles tierra a los tomas de la cocina.", 4,
                "Buen trabajo y llegó a la hora. Es más cara que otros electricistas.",
            ),
        ],
    },
    {
        "email": "sandra.pintora@findmyworker.com",
        "first_name": "Sandra",
        "last_name": "Peña",
        "phone_number": "+57 300 000 0009",
        "profession": "PAINTER",
        "bio": (
            "Pinto interiores: habitaciones, salas y apartamentos para entregar en arriendo. "
            "Resano, lijo y estuco antes de pintar, y protejo los pisos y los muebles."
        ),
        "years_experience": 5,
        "hourly_rate": Decimal("26000.00"),
        "location": (-74.2150, 11.2340),
        "orders": [
            _job(
                HERNAN, 18, 380_000, "Pintar un apartamento de dos habitaciones para arrendarlo.", 5,
                "Cubrió los muebles, recogió todo y terminó un día antes.",
            ),
            _job(
                PAOLA, 70, 110_000, "Resanar y pintar una pared que tenía humedad.", 4,
                "Muy amable. La pared quedó bien, aunque necesitó una mano más de pintura.",
            ),
        ],
    },
    {
        "email": "wilmer.albanil@findmyworker.com",
        "first_name": "Wilmer",
        "last_name": "Pérez",
        "phone_number": "+57 300 000 0010",
        "profession": "MASON",
        "bio": (
            "Maestro de obra con 18 años de experiencia. Remodelación de cocinas y baños, "
            "pisos, enchape y muros. En las obras grandes voy con ayudante."
        ),
        "years_experience": 18,
        "hourly_rate": Decimal("33000.00"),
        "location": (-74.2215, 11.1965),
        "orders": [
            _job(
                JULIAN, 25, 950_000, "Enchapar el baño principal, piso y paredes.", 5,
                "El enchape quedó parejo y cobró lo acordado.",
            ),
            _job(
                MARTA, 80, 600_000, "Levantar un muro en el patio.", 3,
                "El muro quedó bien, pero se demoró una semana más y dejó escombros en la entrada.",
            ),
        ],
    },
    {
        "email": "rafael.albanil@findmyworker.com",
        "first_name": "Rafael",
        "last_name": "Gómez",
        "phone_number": "+57 300 000 0011",
        "profession": "MASON",
        "bio": (
            "Albañil. Me dedico sobre todo a la humedad y las goteras: impermeabilizo terrazas y placas, "
            "arreglo grietas y reviso bajantes. También hago resanes y andenes."
        ),
        "years_experience": 11,
        "hourly_rate": Decimal("38000.00"),
        "location": (-74.1710, 11.2360),
        "orders": [
            _job(
                PAOLA, 10, 350_000, "Cae una gotera en la sala cada vez que llueve.", 5,
                "Vino el día que dijo, encontró la gotera y dejó la terraza limpia. Ya llovió y no cayó nada.",
            ),
            _job(
                HERNAN, 55, 480_000, "Reparar las grietas de la fachada.", 5,
                "Honrado: me dijo que una parte no hacía falta y cobró menos.",
            ),
        ],
    },
    {
        "email": "oscar.carpintero@findmyworker.com",
        "first_name": "Óscar",
        "last_name": "Martínez",
        "phone_number": "+57 300 000 0012",
        "profession": "CARPENTER",
        "bio": (
            "Carpintero. Hago clósets, cocinas integrales y muebles a la medida, en madera y en aglomerado. "
            "Tomo las medidas en la casa y entrego instalado."
        ),
        "years_experience": 14,
        "hourly_rate": Decimal("36000.00"),
        "location": (-74.2085, 11.2425),
        "orders": [
            _job(
                MARTA, 30, 1_200_000, "Un clóset a la medida para la habitación principal.", 5,
                "Entregó el clóset en la fecha que prometió y quedó exacto.",
            ),
            _job(
                JULIAN, 100, 1_800_000, "Muebles de cocina en aglomerado.", 4,
                "La cocina quedó muy bonita, pero subió el precio a mitad del trabajo por unas bisagras.",
            ),
        ],
    },
    {
        "email": "diana.carpintera@findmyworker.com",
        "first_name": "Diana",
        "last_name": "Rojas",
        "phone_number": "+57 300 000 0013",
        "profession": "CARPENTER",
        "bio": (
            "Reparo puertas, ventanas, camas y muebles que se hincharon o se aflojaron con la humedad. "
            "Cambio bisagras y chapas, lijo y pinto."
        ),
        "years_experience": 6,
        "hourly_rate": Decimal("30000.00"),
        "location": (-74.1900, 11.2670),
        "orders": [
            _job(
                HERNAN, 14, 75_000, "La puerta del baño se hinchó y no cierra.", 5,
                "Puntual y muy amable. Barrió el aserrín antes de irse.",
            ),
            _job(
                PAOLA, 65, 90_000, "Arreglar una cama y dos sillas que están flojas.", 5,
                "Trabajó con calma y cobró lo que dijo.",
            ),
        ],
    },
    {
        "email": "kevin.aires@findmyworker.com",
        "first_name": "Kevin",
        "last_name": "Acosta",
        "phone_number": "+57 300 000 0014",
        "profession": "OTHER",
        "bio": (
            "Técnico en aire acondicionado y refrigeración. Instalación, mantenimiento, carga de gas "
            "y limpieza de minisplit. También reparo neveras y lavadoras."
        ),
        "years_experience": 7,
        "hourly_rate": Decimal("42000.00"),
        "location": (-74.2235, 11.2015),
        "orders": [
            _job(
                JULIAN, 5, 130_000, "El aire acondicionado del cuarto prende pero no enfría.", 5,
                "Llegó a tiempo, lavó el equipo y no ensució nada. Enfría como nuevo.",
            ),
            _job(
                MARTA, 45, 160_000, "Mantenimiento de dos aires acondicionados.", 4,
                "Buen trato y los aires quedaron bien. La noche anterior le recordé la cita.",
            ),
        ],
    },
    {
        "email": "nestor.cerrajero@findmyworker.com",
        "first_name": "Néstor",
        "last_name": "Castro",
        "phone_number": "+57 300 000 0015",
        "profession": "OTHER",
        "bio": (
            "Cerrajero con 20 años en el centro de Santa Marta. Abro puertas sin dañarlas, cambio guardas "
            "y chapas, y hago copias de llaves. Pido un documento antes de abrir una casa."
        ),
        "years_experience": 20,
        "hourly_rate": Decimal("35000.00"),
        "location": (-74.2050, 11.2400),
        "orders": [
            _job(
                PAOLA, 3, 80_000, "Se me quedaron las llaves adentro del apartamento.", 5,
                "Abrió sin dañar la chapa y cobró el mismo precio que me dijo al principio.",
            ),
            _job(
                HERNAN, 50, 110_000, "Cambiar las guardas de dos puertas.", 4,
                "Rápido y decente, aunque dejó viruta en el piso y me tocó barrer.",
            ),
        ],
    },
]
