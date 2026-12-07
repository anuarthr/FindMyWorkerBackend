"""The MCP server against the real API: views, serializers, permissions and JWTs.

The contract tests prove the server's rules on a fake API; these prove the fake was
honest. Every request goes through Django's test client into PostGIS.
"""

from __future__ import annotations

from asgiref.sync import sync_to_async
from django.core.cache import cache
from django.test import TestCase

from mcp_server.config import Config
from mcp_server.server import create_server
from mcp_server.tests.django_support import (
    API_URL,
    CLIENT_EMAIL,
    TEST_PASSWORD,
    DjangoTransport,
    create_santa_marta_data,
)
from mcp_server.tests.helpers import Person, connect, text_of
from mcp_server.untrusted import WITHHELD_TEXT
from orders.models import ServiceOrder
from users.models import RecommendationLog

PRIVATE = ("@example.com", "+57 300 555", "Calle privada", "client_email", "phone_number")


class McpServerAgainstTheApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.city = create_santa_marta_data()

    def setUp(self):
        cache.clear()  # TF-IDF model and throttle counters
        self.transport = DjangoTransport()
        self.server = create_server(
            Config(api_url=API_URL, email=CLIENT_EMAIL, password=TEST_PASSWORD),
            transport=self.transport,
            log_level="WARNING",
        )

    def worker_id(self, name: str) -> int:
        return self.city.workers[name].id

    def assert_nothing_private(self, result) -> None:
        shown = text_of(result) + repr(result.structured_content)
        for marker in PRIVATE:
            self.assertNotIn(marker, shown)

    async def test_search_finds_the_plumber_near_the_centre_without_a_session(self):
        async with connect(self.server) as client:
            result = await client.call_tool(
                "buscar_trabajadores", {"consulta": "se me sale el agua del lavamanos", "zona": "centro_historico"}
            )
        self.assertFalse(result.is_error, text_of(result))
        found = [worker["trabajador_id"] for worker in result.structured_content["trabajadores"]]
        self.assertEqual(found[0], self.worker_id("carlos"))
        self.assertNotIn(self.worker_id("jorge"), found)  # not verified
        self.assertLess(result.structured_content["trabajadores"][0]["distancia_km"], 2)
        self.assertEqual(self.transport.calls, [("POST", "/api/users/workers/recommend/", False)])
        self.assert_nothing_private(result)

    async def test_radius_keeps_only_close_workers(self):
        async with connect(self.server) as client:
            result = await client.call_tool(
                "buscar_trabajadores",
                {"consulta": "pintar el apartamento", "zona": "el_rodadero", "radio_km": 3},
            )
        workers = result.structured_content["trabajadores"]
        self.assertIn(self.worker_id("miguel"), [worker["trabajador_id"] for worker in workers])
        self.assertTrue(all(worker["distancia_km"] <= 3 for worker in workers))

    async def test_each_search_is_logged_once_and_no_click_or_hire_is_sent(self):
        async with connect(self.server, person=Person("accept")) as client:
            await client.call_tool("buscar_trabajadores", {"consulta": "fuga de agua"})
            await client.call_tool(
                "crear_solicitud_servicio",
                {"trabajador_id": self.worker_id("carlos"), "descripcion": "Arreglar una fuga de agua en el baño."},
            )
        logs = await sync_to_async(list)(RecommendationLog.objects.values("user", "worker_clicked", "worker_hired"))
        self.assertEqual(logs, [{"user": None, "worker_clicked": None, "worker_hired": None}])

    async def test_profile_from_the_real_serializer_is_an_allowlist(self):
        async with connect(self.server) as client:
            result = await client.call_tool("ver_perfil_trabajador", {"trabajador_id": self.worker_id("carlos")})
        self.assertFalse(result.is_error, text_of(result))
        data = result.structured_content
        self.assertEqual((data["nombre"], data["zona_cercana"], data["oficio"]), ("Carlos R.", "Centro Histórico", "PLUMBER"))
        self.assertEqual(data["tarifa_por_hora_cop"], 35000.0)
        self.assert_nothing_private(result)
        self.assertEqual(
            self.transport.calls,
            [("POST", "/api/auth/login/", False), ("GET", f"/api/workers/{self.worker_id('carlos')}/", True)],
        )

    async def test_reviews_from_the_database_with_the_injection_withheld(self):
        async with connect(self.server) as client:
            result = await client.call_tool("ver_resenas_trabajador", {"trabajador_id": self.worker_id("carlos")})
        data = result.structured_content
        self.assertEqual(data["total_resenas"], 3)
        self.assertEqual(sorted(review["calificacion"] for review in data["resenas"]), [2, 4, 5])
        self.assertIn(WITHHELD_TEXT, [review["comentario"] for review in data["resenas"]])
        self.assertNotIn("el peor", text_of(result))
        self.assertEqual(len(data["avisos"]), 1)

    async def test_an_accepted_confirmation_creates_exactly_one_order(self):
        before = await ServiceOrder.objects.acount()
        description = "Arreglar la fuga del lavamanos del baño, mañana por la mañana."
        async with connect(self.server, person=Person("accept")) as client:
            result = await client.call_tool(
                "crear_solicitud_servicio", {"trabajador_id": self.worker_id("carlos"), "descripcion": description}
            )
        self.assertFalse(result.is_error, text_of(result))
        self.assertTrue(result.structured_content["creada"])
        self.assertEqual(await ServiceOrder.objects.acount(), before + 1)
        order = await ServiceOrder.objects.select_related("client").aget(pk=result.structured_content["orden"]["orden_id"])
        self.assertEqual((order.client.email, order.worker_id, order.status), (CLIENT_EMAIL, self.worker_id("carlos"), "PENDING"))
        self.assertEqual(order.description, description)
        self.assert_nothing_private(result)

    async def test_declined_or_impossible_requests_create_nothing(self):
        before = await ServiceOrder.objects.acount()
        async with connect(self.server, person=Person("decline")) as client:
            declined = await client.call_tool(
                "crear_solicitud_servicio",
                {"trabajador_id": self.worker_id("sofia"), "descripcion": "Hacer un closet de madera a la medida."},
            )
        person = Person("accept")
        async with connect(self.server, person=person) as client:
            unverified = await client.call_tool(
                "crear_solicitud_servicio",
                {"trabajador_id": self.worker_id("jorge"), "descripcion": "Destapar el desagüe de la cocina."},
            )
        self.assertFalse(declined.structured_content["creada"])
        self.assertTrue(unverified.is_error)
        self.assertEqual(person.questions, [])
        self.assertEqual(await ServiceOrder.objects.acount(), before)

    async def test_only_the_accounts_own_orders_are_visible(self):
        own = self.city.orders["orden_ana_pintura"].id
        foreign = self.city.orders["orden_pedro_lucia"].id
        async with connect(self.server) as client:
            mine = await client.call_tool("consultar_estado_orden", {"orden_id": own})
            theirs = await client.call_tool("consultar_estado_orden", {"orden_id": foreign})
            missing = await client.call_tool("consultar_estado_orden", {"orden_id": 999_999})
        self.assertEqual(mine.structured_content["estado"], "ACCEPTED")
        self.assertEqual(mine.structured_content["trabajador"], "Miguel T.")
        self.assert_nothing_private(mine)
        self.assertTrue(theirs.is_error and missing.is_error)
        self.assertEqual(
            text_of(theirs).replace(str(foreign), "N"), text_of(missing).replace("999999", "N")
        )

    async def test_wrong_password_is_reported_without_echoing_it(self):
        server = create_server(
            Config(api_url=API_URL, email=CLIENT_EMAIL, password="no-es-la-clave"),
            transport=DjangoTransport(),
            log_level="WARNING",
        )
        async with connect(server) as client:
            result = await client.call_tool("ver_perfil_trabajador", {"trabajador_id": self.worker_id("carlos")})
        self.assertTrue(result.is_error)
        self.assertIn("rechazó FMW_EMAIL y FMW_PASSWORD", text_of(result))
        self.assertNotIn("no-es-la-clave", text_of(result))
