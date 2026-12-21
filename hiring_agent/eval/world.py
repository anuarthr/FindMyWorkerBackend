"""
A toolbox over invented workers (data/world.json): the same answers every time,
with no database and no search model, so a change in the figures comes from the
agent and not from the search.
"""
import json
from pathlib import Path

from hiring_agent.tools import Review, Worker
from mcp_server.untrusted import fold
from mcp_server.zones import coordinates, distance_km

WORLD_FILE = Path(__file__).resolve().parent / 'data' / 'world.json'
RESULTS = 5


class World:
    def __init__(self, path=WORLD_FILE):
        self.entries = json.loads(Path(path).read_text(encoding='utf-8'))['workers']

    def search(self, consulta, oficio=None, zona=None, calificacion_minima=None):
        words = fold(consulta).replace(',', ' ').replace('.', ' ').split()
        found = []
        for entry in self.entries:
            matches = any(word.startswith(stem) for word in words for stem in entry['palabras'])
            # Like the real search (is_verified is a hard filter there too).
            if not entry['verified'] or entry['rating'] < (calificacion_minima or 0):
                continue
            # OTHER covers many trades: there the words decide.
            if oficio not in (None, entry['profession']) or (oficio in (None, 'OTHER') and not matches):
                continue
            found.append((matches, self._worker(entry, zona)))
        found.sort(key=lambda item: (not item[0], -item[1].rating, item[1].distance_km or 0))
        return [worker for _, worker in found[:RESULTS]]

    def reviews(self, worker_id):
        entry = next(entry for entry in self.entries if entry['id'] == worker_id)
        return [Review(rating, comment) for rating, comment in entry['reviews']]

    @staticmethod
    def _worker(entry, zone):
        distance = None
        if zone:
            distance = round(distance_km(*coordinates(zone), *coordinates(entry['zona'])), 1)
        return Worker(
            id=entry['id'], first_name=entry['first_name'], last_name=entry['last_name'],
            profession=entry['profession'], verified=entry['verified'], rating=entry['rating'],
            hourly_rate=entry['hourly_rate'], years=entry['years'], distance_km=distance, bio=entry['bio'],
        )
