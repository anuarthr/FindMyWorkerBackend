"""
El punto de un trabajador que reciben las demás cuentas: dice en qué zona está, no dónde.

El mapa se parte en celdas y a cada trabajador le toca un lugar fijo de la suya. De ese lugar
sale todo lo que se manda a otras cuentas: las coordenadas, la distancia, el radio y el orden
por cercanía. El punto que marcó el trabajador solo lo reciben él y los administradores.
"""
import math
from random import Random

from django.contrib.gis.geos import Point

# Lado de la celda, en grados: unos 550 m. Si cambia, los perfiles guardados siguen con el
# anterior hasta que se guarden otra vez: hace falta una migración como la 0012.
CELL = 0.005


def public_point(point, owner_id):
    """
    El lugar que le toca a `owner_id` en la celda donde está `point`, o None si no hay punto.

    Solo depende de esas dos cosas. Moverse dentro de la celda no lo cambia, y dos
    trabajadores de la misma celda no salen uno encima del otro en el mapa. Está en la mitad
    central, así que nunca queda a más de 600 m del punto de verdad.
    """
    if point is None:
        return None
    # Con la misma semilla, random() da siempre lo mismo, también en otra versión de Python.
    place = Random(owner_id)
    x, y = ((math.floor(value / CELL) + 0.25 + place.random() / 2) * CELL for value in (point.x, point.y))
    return Point(round(x, 6), round(y, 6), srid=point.srid)
