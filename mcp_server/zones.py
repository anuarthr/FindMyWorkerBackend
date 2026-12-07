"""Santa Marta zones that the search tool accepts instead of raw coordinates.

A closed list of named zones keeps the model from inventing coordinates, and it is
also what a profile shows instead of the worker's exact location. Values come from
OpenStreetMap through Nominatim, queried on 2026-12-07 and rounded to four
decimals (about 11 m). Data (c) OpenStreetMap contributors, ODbL.
"""

from __future__ import annotations

import math
from typing import Literal

Zone = Literal[
    "centro_historico",
    "el_rodadero",
    "taganga",
    "gaira",
    "bello_horizonte",
    "pozos_colorados",
    "mamatoco",
    "bastidas",
]

# zone key -> (latitude, longitude, display name, OpenStreetMap object used)
ZONES: dict[str, tuple[float, float, str, str]] = {
    "centro_historico": (11.2435, -74.2110, "Centro Histórico", "way, commercial"),
    "el_rodadero": (11.2084, -74.2310, "El Rodadero", "node, locality"),
    "taganga": (11.2684, -74.1894, "Taganga", "way, village"),
    "gaira": (11.1929, -74.2238, "Gaira", "node, village"),
    "bello_horizonte": (11.1698, -74.2332, "Bello Horizonte", "way, beach"),
    "pozos_colorados": (11.1619, -74.2224, "Pozos Colorados", "way, residential"),
    "mamatoco": (11.2327, -74.1641, "Mamatoco", "node, locality"),
    "bastidas": (11.2349, -74.2171, "Bastidas", "way, residential"),
}

_EARTH_RADIUS_KM = 6371.0


def coordinates(zone: str) -> tuple[float, float]:
    """(latitude, longitude) of a known zone."""
    lat, lng, _, _ = ZONES[zone]
    return lat, lng


def display_name(zone: str) -> str:
    return ZONES[zone][2]


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance (haversine)."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * _EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def nearest_zone(lat: float | None, lng: float | None, max_km: float = 3.0) -> str | None:
    """Key of the closest zone within ``max_km``, or None (also without a location)."""
    if lat is None or lng is None:
        return None
    best_key, best_km = None, max_km
    for key, (zone_lat, zone_lng, _, _) in ZONES.items():
        km = distance_km(lat, lng, zone_lat, zone_lng)
        if km <= best_km:
            best_key, best_km = key, km
    return best_key
