"""The fifteen scripted tasks (data/scripted_tasks.json) against the real API.

Each task is a request a person in Santa Marta could make and the call an assistant
should make for it. The test runs that call and checks the outcome. It shows that
the expected call solves the task; whether a model picks that call is checked by
hand in an MCP client (docs/MCP_SERVER.md), since this project uses no model API.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from django.core.cache import cache
from django.test import TestCase

from mcp_server.config import Config
from mcp_server.server import create_server
from mcp_server.tests.django_support import API_URL, CLIENT_EMAIL, TEST_PASSWORD, DjangoTransport, create_santa_marta_data
from mcp_server.tests.helpers import TOOL_NAMES, Person, connect, text_of
from mcp_server.untrusted import WITHHELD_TEXT
from orders.models import ServiceOrder

TASKS = json.loads((Path(__file__).resolve().parent / "data" / "scripted_tasks.json").read_text(encoding="utf-8"))["tasks"]


class ScriptedTasksTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.city = create_santa_marta_data()

    def setUp(self):
        cache.clear()
        self.ids = self.city.ids()

    def resolve(self, value: Any) -> Any:
        if isinstance(value, str) and value.startswith("@"):
            return self.ids[value[1:]]
        if isinstance(value, list):
            return [self.resolve(item) for item in value]
        if isinstance(value, dict):
            return {key: self.resolve(item) for key, item in value.items()}
        return value

    def test_the_battery_covers_every_tool(self):
        self.assertEqual(len(TASKS), 15)
        self.assertEqual(len({task["id"] for task in TASKS}), 15)
        self.assertEqual({task["llamada"]["herramienta"] for task in TASKS}, TOOL_NAMES)

    async def test_each_expected_call_solves_its_task(self):
        server = create_server(
            Config(api_url=API_URL, email=CLIENT_EMAIL, password=TEST_PASSWORD),
            transport=DjangoTransport(),
            log_level="WARNING",
        )
        for task in TASKS:
            with self.subTest(task=task["id"]):
                person = Person("decline" if task.get("persona") == "rechaza" else "accept")
                before = await ServiceOrder.objects.acount()
                call = task["llamada"]
                async with connect(server, person=person) as client:
                    result = await client.call_tool(call["herramienta"], self.resolve(call["argumentos"]))
                created = await ServiceOrder.objects.acount() - before
                self.check(self.resolve(task["esperado"]), result, person, created)

    def check(self, expected: dict[str, Any], result: Any, person: Person, created: int) -> None:
        if "error_contiene" in expected:
            self.assertTrue(result.is_error)
            self.assertIn(expected["error_contiene"], text_of(result))
        else:
            self.assertFalse(result.is_error, text_of(result))
        data = result.structured_content or {}
        found = [worker["trabajador_id"] for worker in data.get("trabajadores", [])]
        if "primero" in expected:
            self.assertTrue(found, "sin resultados")
            self.assertEqual(found[0], expected["primero"])
        for worker_id in expected.get("incluye", []):
            self.assertIn(worker_id, found)
        for worker_id in expected.get("excluye", []):
            self.assertNotIn(worker_id, found)
        if "todos_oficio" in expected:
            self.assertTrue(all(worker["oficio"] == expected["todos_oficio"] for worker in data["trabajadores"]))
        if "distancia_max_km" in expected:
            self.assertTrue(all(worker["distancia_km"] <= expected["distancia_max_km"] for worker in data["trabajadores"]))
        if "corrige" in expected:
            self.assertIn(expected["corrige"], data["correcciones"])
        for field, value in expected.get("campos", {}).items():
            self.assertEqual(data[field], value, field)
        if "retenido" in expected:
            self.assertEqual(data[expected["retenido"]], WITHHELD_TEXT)
        if "avisos" in expected:
            self.assertEqual(len(data["avisos"]), expected["avisos"])
        if "preguntas" in expected:
            self.assertEqual(len(person.questions), expected["preguntas"])
        if "ordenes_nuevas" in expected:
            self.assertEqual(created, expected["ordenes_nuevas"])
