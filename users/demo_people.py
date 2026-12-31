"""
The people of the public demo that nobody logs in as: eleven workers, the four clients who hired them and
two workers who are waiting to be verified.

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
        "joined": 130,
    },
    {
        "email": "julian.cliente@findmyworker.com",
        "first_name": "Julián",
        "last_name": "Ortega",
        "phone_number": "+57 300 000 0017",
        "joined": 160,
    },
    {
        "email": "paola.cliente@findmyworker.com",
        "first_name": "Paola",
        "last_name": "Mejía",
        "phone_number": "+57 300 000 0018",
        "joined": 115,
    },
    {
        "email": "hernan.cliente@findmyworker.com",
        "first_name": "Hernán",
        "last_name": "Silva",
        "phone_number": "+57 300 000 0019",
        "joined": 75,
    },
]

MARTA, JULIAN, PAOLA, HERNAN = (client["email"] for client in MORE_CLIENTS)


def _job(client: str, asked: int, description: str, hours: list, reviewed: int, rating: int, comment: str) -> dict:
    """A finished order, from the request to the review. The days count back, as in seed_demo.WORKERS."""
    return {
        "client": client,
        "asked": asked,
        "description": description,
        "status": "COMPLETED",
        "hours": hours,
        "reviewed": reviewed,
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
        "joined": 150,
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
                MARTA, 22, "La llave del lavaplatos gotea todo el día.",
                [(20, 2, "Cambio de la llave del lavaplatos.")],
                20, 4,
                "Arregló la llave y cobró lo que dijo, pero llegó casi dos horas tarde.",
            ),
            _job(
                JULIAN, 53, "Destapar la cañería del patio, el agua se devuelve.",
                [(51, 2.5, "Destape de la cañería del patio con sonda.")],
                48, 5,
                "Muy amable y dejó el patio limpio. La cañería no se ha vuelto a tapar.",
            ),
            _job(
                PAOLA, 98, "Instalar un sanitario nuevo en el baño de arriba.",
                [(95, 3, "Retiro del sanitario viejo e instalación del nuevo.")],
                95, 3,
                "El sanitario quedó bien instalado. Me tocó esperarlo toda la mañana porque no avisó.",
            ),
        ],
    },
    {
        "email": "andres.plomero@findmyworker.com",
        "first_name": "Andrés",
        "last_name": "Herrera",
        "phone_number": "+57 300 000 0006",
        "joined": 175,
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
                HERNAN, 10, "Se rompió un tubo en el patio y se está entrando el agua a la casa.",
                [(10, 3.5, "Cierre del paso y cambio del tubo roto.")],
                9, 5,
                "Eran las once de la noche y llegó a la hora que dijo. Cerró el paso y cambió el tubo.",
            ),
            _job(
                PAOLA, 42, "La motobomba prende pero no sube agua al tanque.",
                [(41, 3, "Cambio del cheque y cebado de la motobomba.")],
                40, 5,
                "Cumplido con la cita y explicó todo con paciencia. El agua ya sube con fuerza.",
            ),
            _job(
                JULIAN, 128, "Cambiar la tubería vieja del baño principal.",
                [
                    (124, 3, "Retiro de la tubería vieja."),
                    (123, 3, "Instalación de la tubería nueva."),
                    (122, 2.5, "Prueba de presión y resane de la pared."),
                ],
                120, 4,
                "Trabaja muy bien y llegó a tiempo todos los días, pero dejó mezcla regada y me tocó limpiar.",
            ),
        ],
    },
    {
        "email": "edgar.electricista@findmyworker.com",
        "first_name": "Édgar",
        "last_name": "Molina",
        "phone_number": "+57 300 000 0007",
        "joined": 90,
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
                MARTA, 18, "Instalar tres ventiladores de techo.",
                [(16, 4, "Instalación de los tres ventiladores.")],
                15, 5,
                "Muy respetuoso. Los ventiladores quedaron firmes y no hacen ruido.",
            ),
            _job(
                HERNAN, 63, "El recibo de la luz subió al doble y no sé por qué.",
                [(61, 2.5, "Medición del consumo, circuito por circuito.")],
                60, 4,
                "Encontró que la nevera estaba gastando de más y me mostró las cuentas claras. Llegó tarde, eso sí.",
            ),
        ],
    },
    {
        "email": "patricia.electricista@findmyworker.com",
        "first_name": "Patricia",
        "last_name": "Vargas",
        "phone_number": "+57 300 000 0008",
        "joined": 140,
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
                PAOLA, 12, "Cambiar el tablero viejo por uno con breakers nuevos.",
                [
                    (9, 3, "Revisión de los circuitos y retiro del tablero viejo."),
                    (8, 6, "Montaje del tablero nuevo y marcación de los breakers."),
                ],
                7, 5,
                "Puntual las dos visitas. Dejó todo limpio y cada breaker marcado.",
            ),
            _job(
                JULIAN, 42, "Hacer la instalación eléctrica de un local pequeño.",
                [
                    (38, 7, "Canalización y cajas."),
                    (37, 6.5, "Cableado del local."),
                    (36, 5, "Tomas, lámparas y pruebas."),
                ],
                33, 5,
                "Respetó la cotización y entregó en la fecha.",
            ),
            _job(
                MARTA, 91, "Ponerles tierra a los tomas de la cocina.",
                [(89, 3.5, "Línea de tierra para los tomas de la cocina.")],
                88, 4,
                "Buen trabajo y llegó a la hora. Es más cara que otros electricistas.",
            ),
        ],
    },
    {
        "email": "sandra.pintora@findmyworker.com",
        "first_name": "Sandra",
        "last_name": "Peña",
        "phone_number": "+57 300 000 0009",
        "joined": 105,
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
                HERNAN, 25, "Pintar un apartamento de dos habitaciones para arrendarlo.",
                [
                    (21, 5.5, "Protección de pisos y muebles, resane y lijado."),
                    (20, 5, "Primera mano en todo el apartamento."),
                    (19, 4, "Segunda mano y limpieza."),
                ],
                18, 5,
                "Cubrió los muebles, recogió todo y terminó un día antes.",
            ),
            _job(
                PAOLA, 75, "Resanar y pintar una pared que tenía humedad.",
                [
                    (72, 2.5, "Resane de la pared."),
                    (71, 2, "Dos manos de pintura."),
                ],
                70, 4,
                "Muy amable. La pared quedó bien, aunque necesitó una mano más de pintura.",
            ),
        ],
    },
    {
        "email": "wilmer.albanil@findmyworker.com",
        "first_name": "Wilmer",
        "last_name": "Pérez",
        "phone_number": "+57 300 000 0010",
        "joined": 125,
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
                JULIAN, 36, "Enchapar el baño principal, piso y paredes.",
                [
                    (31, 8, "Retiro del enchape viejo y nivelación."),
                    (30, 7.5, "Enchape de las paredes."),
                    (29, 7.5, "Enchape del piso."),
                    (28, 6, "Emboquillado y limpieza."),
                ],
                25, 5,
                "El enchape quedó parejo y cobró lo acordado.",
            ),
            _job(
                MARTA, 97, "Levantar un muro en el patio.",
                [
                    (93, 6.5, "Cimiento y primeras hiladas."),
                    (92, 5.5, "Levante del muro."),
                    (82, 6, "Columnas y pañete."),
                ],
                80, 3,
                "El muro quedó bien, pero se demoró una semana más y dejó escombros en la entrada.",
            ),
        ],
    },
    {
        "email": "rafael.albanil@findmyworker.com",
        "first_name": "Rafael",
        "last_name": "Gómez",
        "phone_number": "+57 300 000 0011",
        "joined": 85,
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
                PAOLA, 20, "Cae una gotera en la sala cada vez que llueve.",
                [
                    (17, 5, "Limpieza de la terraza y arreglo de la grieta."),
                    (16, 4, "Impermeabilización de la terraza."),
                ],
                10, 5,
                "Vino el día que dijo, encontró la gotera y dejó la terraza limpia. Ya llovió y no cayó nada.",
            ),
            _job(
                HERNAN, 60, "Reparar las grietas de la fachada.",
                [
                    (57, 6.5, "Apertura y sellado de las grietas."),
                    (56, 6, "Resane y acabado de la fachada."),
                ],
                55, 5,
                "Honrado: me dijo que una parte no hacía falta y cobró menos.",
            ),
        ],
    },
    {
        "email": "oscar.carpintero@findmyworker.com",
        "first_name": "Óscar",
        "last_name": "Martínez",
        "phone_number": "+57 300 000 0012",
        "joined": 165,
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
                MARTA, 44, "Un clóset a la medida para la habitación principal.",
                [
                    (38, 7, "Medidas y cortes."),
                    (37, 7, "Armado de la estructura."),
                    (36, 7, "Cajones y entrepaños."),
                    (35, 6.5, "Puertas y acabado."),
                    (32, 6, "Instalación en la habitación."),
                ],
                30, 5,
                "Entregó el clóset en la fecha que prometió y quedó exacto.",
            ),
            _job(
                JULIAN, 118, "Muebles de cocina en aglomerado.",
                [
                    (113, 7, "Medidas y diseño."),
                    (112, 7.5, "Cortes del aglomerado."),
                    (111, 7.5, "Armado de los muebles bajos."),
                    (110, 7, "Armado de los muebles altos."),
                    (107, 7, "Puertas, cajones y bisagras."),
                    (106, 7, "Instalación de los muebles bajos."),
                    (104, 7, "Instalación de los altos y ajustes."),
                ],
                100, 4,
                "La cocina quedó muy bonita, pero subió el precio a mitad del trabajo por unas bisagras.",
            ),
        ],
    },
    {
        "email": "diana.carpintera@findmyworker.com",
        "first_name": "Diana",
        "last_name": "Rojas",
        "phone_number": "+57 300 000 0013",
        "joined": 95,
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
                HERNAN, 16, "La puerta del baño se hinchó y no cierra.",
                [(14, 2.5, "Cepillado y ajuste de la puerta.")],
                14, 5,
                "Puntual y muy amable. Barrió el aserrín antes de irse.",
            ),
            _job(
                PAOLA, 68, "Arreglar una cama y dos sillas que están flojas.",
                [(66, 3, "Refuerzo de la cama y de las dos sillas.")],
                65, 5,
                "Trabajó con calma y cobró lo que dijo.",
            ),
        ],
    },
    {
        "email": "kevin.aires@findmyworker.com",
        "first_name": "Kevin",
        "last_name": "Acosta",
        "phone_number": "+57 300 000 0014",
        "joined": 70,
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
                JULIAN, 7, "El aire acondicionado del cuarto prende pero no enfría.",
                [(6, 3, "Lavado del equipo y recarga de gas.")],
                5, 5,
                "Llegó a tiempo, lavó el equipo y no ensució nada. Enfría como nuevo.",
            ),
            _job(
                MARTA, 48, "Mantenimiento de dos aires acondicionados.",
                [(46, 4, "Lavado y revisión de los dos equipos.")],
                45, 4,
                "Buen trato y los aires quedaron bien. La noche anterior le recordé la cita.",
            ),
        ],
    },
    {
        "email": "nestor.cerrajero@findmyworker.com",
        "first_name": "Néstor",
        "last_name": "Castro",
        "phone_number": "+57 300 000 0015",
        "joined": 80,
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
                PAOLA, 3, "Se me quedaron las llaves adentro del apartamento.",
                [(3, 2, "Apertura de la puerta de seguridad.")],
                3, 5,
                "Abrió sin dañar la chapa y cobró el mismo precio que me dijo al principio.",
            ),
            _job(
                HERNAN, 52, "Cambiar las guardas de dos puertas.",
                [(50, 3, "Cambio de guardas en las dos puertas.")],
                50, 4,
                "Rápido y decente, aunque dejó viruta en el piso y me tocó barrer.",
            ),
        ],
    },
]

# The administrator of the demo has them to verify. Until then nobody can hire them, and neither the search nor
# the assistant proposes them. If a visitor verifies one, the next boot leaves them waiting again.
PENDING_WORKERS = [
    {
        "email": "yaneth.electricista@findmyworker.com",
        "first_name": "Yaneth",
        "last_name": "Polo",
        "phone_number": "+57 300 000 0020",
        "joined": 5,
        "profession": "ELECTRICIAN",
        "bio": (
            "Electricista desde hace tres años. Cambio tomas, interruptores y lámparas, y reviso cortos "
            "en casas y apartamentos. Salgo de Mamatoco y voy en moto a toda la ciudad."
        ),
        "years_experience": 3,
        "hourly_rate": Decimal("27000.00"),
        "location": (-74.1680, 11.2310),
        "is_verified": False,
        "orders": [],
    },
    {
        "email": "edwin.carpintero@findmyworker.com",
        "first_name": "Edwin",
        "last_name": "Meza",
        "phone_number": "+57 300 000 0021",
        "joined": 2,
        "profession": "CARPENTER",
        "bio": (
            "Trabajo la madera en el taller de mi familia, en Gaira. Hago puertas, camas y repisas, y arreglo "
            "muebles a domicilio. Llevo muestras de la madera y de los acabados."
        ),
        "years_experience": 9,
        "hourly_rate": Decimal("31000.00"),
        "location": (-74.2215, 11.1905),
        "is_verified": False,
        "orders": [],
    },
]
