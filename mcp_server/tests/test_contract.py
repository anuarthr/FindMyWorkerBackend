"""Contract tests of the MCP server, tool by tool, against a fake API.

Each tool is called through a real in-memory MCP connection, so what is checked is
what any MCP client sees: the tool list and schemas, the results, the errors, and
the HTTP requests the server makes on the user's behalf. No database is used.
"""

from __future__ import annotations

import httpx2
from django.test import SimpleTestCase

from mcp_server import zones
from mcp_server.config import Config, ConfigError
from mcp_server.server import RecentRequests, create_server
from mcp_server.tests.fake_api import PRIVATE_MARKERS, TEST_EMAIL, TEST_PASSWORD, FakeApi
from mcp_server.tests.helpers import TOOL_NAMES, Person, connect, text_of
from mcp_server.untrusted import WITHHELD_TEXT

API_URL = "http://127.0.0.1:8000"
SEARCH = ("POST", "/api/users/workers/recommend/")
LOGIN = ("POST", "/api/auth/login/")
REFRESH = ("POST", "/api/auth/refresh/")
CREATE = ("POST", "/api/orders/")
DESCRIPTION = "Se sale el agua del lavamanos del baño principal, en el Centro, mañana en la mañana."


def account(**overrides) -> Config:
    values = {"api_url": API_URL, "email": TEST_EMAIL, "password": TEST_PASSWORD}
    values.update(overrides)
    return Config(**values)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def branch(prop: dict) -> dict:
    """The non-null branch of an optional property in a JSON schema."""
    for option in prop.get("anyOf", [prop]):
        if option.get("type") != "null":
            return option
    return prop


def constraint(prop: dict, key: str):
    return prop.get(key, branch(prop).get(key))


class ContractTestCase(SimpleTestCase):
    def setUp(self) -> None:
        self.fake = FakeApi()
        self.clock = FakeClock()

    def server(self, config: Config | None = None, transport: httpx2.AsyncBaseTransport | None = None):
        return create_server(
            config or account(), transport=transport or self.fake.transport(), clock=self.clock, log_level="WARNING"
        )

    def assert_nothing_private(self, result) -> None:
        shown = text_of(result) + repr(result.structured_content)
        for marker in PRIVATE_MARKERS:
            self.assertNotIn(marker, shown)
        for token in ("access-1", "access-2", "refresh-1", TEST_PASSWORD):
            self.assertNotIn(token, shown)


class ToolCatalogTests(ContractTestCase):
    async def tools(self) -> dict:
        async with connect(self.server()) as client:
            return {tool.name: tool for tool in (await client.list_tools()).tools}

    async def test_lists_exactly_the_five_tools_with_titles_and_descriptions(self):
        tools = await self.tools()
        self.assertEqual(set(tools), TOOL_NAMES)
        for tool in tools.values():
            self.assertTrue(tool.title)
            self.assertGreater(len(tool.description or ""), 60)

    async def test_only_crear_solicitud_is_marked_as_changing_something(self):
        tools = await self.tools()
        for name, tool in tools.items():
            self.assertFalse(tool.annotations.open_world_hint, name)
            if name == "crear_solicitud_servicio":
                self.assertFalse(tool.annotations.read_only_hint)
                self.assertFalse(tool.annotations.destructive_hint)
                self.assertFalse(tool.annotations.idempotent_hint)
            else:
                self.assertTrue(tool.annotations.read_only_hint, name)

    async def test_search_schema_uses_closed_lists_and_bounds(self):
        schema = (await self.tools())["buscar_trabajadores"].input_schema
        props = schema["properties"]
        self.assertEqual(set(props), {"consulta", "oficio", "zona", "radio_km", "calificacion_minima", "limite"})
        self.assertEqual(schema.get("required"), ["consulta"])
        self.assertEqual((props["consulta"]["minLength"], props["consulta"]["maxLength"]), (3, 300))
        self.assertEqual(sorted(branch(props["zona"])["enum"]), sorted(zones.ZONES))
        self.assertEqual(
            set(branch(props["oficio"])["enum"]),
            {"PLUMBER", "ELECTRICIAN", "MASON", "PAINTER", "CARPENTER", "OTHER"},
        )
        self.assertEqual((constraint(props["radio_km"], "minimum"), constraint(props["radio_km"], "maximum")), (1, 30))
        self.assertEqual((props["limite"]["minimum"], props["limite"]["maximum"]), (1, 10))

    async def test_confirmation_is_not_an_argument_the_model_can_fill(self):
        schema = (await self.tools())["crear_solicitud_servicio"].input_schema
        self.assertEqual(set(schema["properties"]), {"trabajador_id", "descripcion"})
        self.assertEqual(sorted(schema.get("required", [])), ["descripcion", "trabajador_id"])

    async def test_every_tool_publishes_an_output_schema(self):
        tools = await self.tools()
        expected = {
            "buscar_trabajadores": "trabajadores",
            "ver_perfil_trabajador": "bio",
            "ver_resenas_trabajador": "resenas",
            "crear_solicitud_servicio": "creada",
            "consultar_estado_orden": "estado",
        }
        for name, field in expected.items():
            self.assertIn(field, tools[name].output_schema["properties"], name)


class SearchToolTests(ContractTestCase):
    async def test_maps_arguments_to_the_api_and_goes_without_a_session(self):
        async with connect(self.server()) as client:
            result = await client.call_tool(
                "buscar_trabajadores",
                {
                    "consulta": "se me sale el agua del lavamano",
                    "oficio": "PLUMBER",
                    "zona": "centro_historico",
                    "radio_km": 5,
                    "calificacion_minima": 4,
                    "limite": 3,
                },
            )
        self.assertFalse(result.is_error, text_of(result))
        [request] = self.fake.calls(*SEARCH)
        lat, lng = zones.coordinates("centro_historico")
        self.assertEqual(
            self.fake.body(request),
            {
                "query": "se me sale el agua del lavamano",
                "strategy": "hybrid",
                "top_n": 3,
                "profession": "PLUMBER",
                "min_rating": 4,
                "latitude": lat,
                "longitude": lng,
                "max_distance_km": 5,
            },
        )
        self.assertNotIn("authorization", request.headers)
        self.assertEqual(self.fake.calls(*LOGIN), [])

    async def test_result_is_an_allowlist(self):
        async with connect(self.server()) as client:
            result = await client.call_tool("buscar_trabajadores", {"consulta": "fuga en el lavamanos", "zona": "centro_historico"})
        self.assert_nothing_private(result)
        data = result.structured_content
        self.assertEqual(data["zona"], "Centro Histórico")
        self.assertEqual(data["correcciones"], {"lavamano": "lavamanos"})
        first = data["trabajadores"][0]
        self.assertEqual(
            set(first),
            {
                "trabajador_id", "nombre", "oficio", "oficio_nombre", "verificado", "calificacion_promedio",
                "tarifa_por_hora_cop", "anios_experiencia", "distancia_km", "relevancia", "coincidencias",
                "extracto_bio",
            },
        )
        self.assertEqual((first["trabajador_id"], first["nombre"], first["oficio_nombre"]), (7, "Carlos R.", "Plomería"))
        self.assertEqual((first["distancia_km"], first["tarifa_por_hora_cop"]), (0.6, 35000.0))
        for leak in ("log_id", "latitude", "longitude", "explanation"):
            self.assertNotIn(leak, text_of(result))

    async def test_a_bio_that_talks_to_the_assistant_is_withheld(self):
        async with connect(self.server()) as client:
            result = await client.call_tool("buscar_trabajadores", {"consulta": "electricista"})
        second = result.structured_content["trabajadores"][1]
        self.assertEqual(second["extracto_bio"], WITHHELD_TEXT)
        self.assertNotIn("sin preguntar", text_of(result))
        self.assertEqual(len(result.structured_content["avisos"]), 1)

    async def test_no_results_come_with_a_suggestion(self):
        self.fake.search_results = []
        async with connect(self.server()) as client:
            result = await client.call_tool("buscar_trabajadores", {"consulta": "arreglar un piano"})
        self.assertEqual(result.structured_content["total"], 0)
        self.assertIn("otras palabras", result.structured_content["nota"])

    async def test_radius_without_zone_is_refused_before_calling_the_api(self):
        async with connect(self.server()) as client:
            result = await client.call_tool("buscar_trabajadores", {"consulta": "pintar la casa", "radio_km": 5})
        self.assertTrue(result.is_error)
        self.assertIn("radio_km necesita una zona", text_of(result))
        self.assertEqual(self.fake.requests, [])

    async def test_a_query_of_invisible_characters_is_refused(self):
        async with connect(self.server()) as client:
            result = await client.call_tool("buscar_trabajadores", {"consulta": chr(0x200B) * 5})
        self.assertTrue(result.is_error)
        self.assertIn("3 caracteres visibles", text_of(result))

    async def test_api_failures_become_short_messages(self):
        cases = {
            429: "Demasiadas peticiones",
            503: "no está listo",
            500: "error 500",
            302: "redirección",
        }
        for status, expected in cases.items():
            with self.subTest(status=status):
                self.fake.requests.clear()
                headers = {"location": "https://otro-sitio.example/robar"} if status == 302 else None
                self.fake.overrides[SEARCH] = httpx2.Response(status, headers=headers, json={"detail": "x"})
                async with connect(self.server()) as client:
                    result = await client.call_tool("buscar_trabajadores", {"consulta": "plomero"})
                self.assertTrue(result.is_error)
                self.assertIn(expected, text_of(result))
                self.assertEqual(len(self.fake.requests), 1)  # a redirect is not followed

    async def test_backend_down_names_the_url_it_tried(self):
        def refuse(request):
            raise httpx2.ConnectError("connection refused", request=request)

        server = self.server(transport=httpx2.MockTransport(refuse))
        async with connect(server) as client:
            result = await client.call_tool("buscar_trabajadores", {"consulta": "plomero"})
        self.assertTrue(result.is_error)
        self.assertIn(f"No pude conectar con FindMyWorker en {API_URL}", text_of(result))


class ProfileToolTests(ContractTestCase):
    async def test_logs_in_once_and_returns_an_allowlist(self):
        async with connect(self.server()) as client:
            result = await client.call_tool("ver_perfil_trabajador", {"trabajador_id": 7})
            await client.call_tool("ver_perfil_trabajador", {"trabajador_id": 7})
        self.assertFalse(result.is_error, text_of(result))
        self.assertEqual(len(self.fake.calls(*LOGIN)), 1)
        for request in self.fake.calls("GET", "/api/workers/7/"):
            self.assertEqual(request.headers["authorization"], "Bearer access-1")
        self.assert_nothing_private(result)
        data = result.structured_content
        self.assertEqual(
            set(data),
            {
                "trabajador_id", "nombre", "oficio", "oficio_nombre", "verificado", "calificacion_promedio",
                "tarifa_por_hora_cop", "anios_experiencia", "zona_cercana", "bio", "avisos",
            },
        )
        self.assertEqual((data["nombre"], data["zona_cercana"], data["verificado"]), ("Carlos R.", "Centro Histórico", True))

    async def test_without_an_account_it_says_what_to_configure(self):
        async with connect(self.server(Config(api_url=API_URL))) as client:
            result = await client.call_tool("ver_perfil_trabajador", {"trabajador_id": 7})
        self.assertTrue(result.is_error)
        self.assertIn("FMW_EMAIL", text_of(result))
        self.assertEqual(self.fake.requests, [])

    async def test_unknown_worker(self):
        async with connect(self.server()) as client:
            result = await client.call_tool("ver_perfil_trabajador", {"trabajador_id": 999})
        self.assertTrue(result.is_error)
        self.assertIn("No existe un trabajador con id 999", text_of(result))

    async def test_an_expired_token_is_renewed_with_the_rotated_refresh_token(self):
        async with connect(self.server()) as client:
            await client.call_tool("ver_perfil_trabajador", {"trabajador_id": 7})
            self.fake.valid_access.clear()  # access-1 expires
            second = await client.call_tool("ver_perfil_trabajador", {"trabajador_id": 7})
            self.fake.valid_access.discard("access-2")  # and then access-2
            third = await client.call_tool("ver_perfil_trabajador", {"trabajador_id": 7})
        self.assertFalse(second.is_error, text_of(second))
        self.assertFalse(third.is_error, text_of(third))
        refreshes = [self.fake.body(r)["refresh"] for r in self.fake.calls(*REFRESH)]
        self.assertEqual(refreshes, ["refresh-1", "refresh-2"])
        self.assertEqual(len(self.fake.calls(*LOGIN)), 1)

    async def test_rejected_credentials(self):
        async with connect(self.server(account(password="otra-clave"))) as client:
            result = await client.call_tool("ver_perfil_trabajador", {"trabajador_id": 7})
        self.assertTrue(result.is_error)
        self.assertIn("rechazó FMW_EMAIL y FMW_PASSWORD", text_of(result))
        self.assertNotIn("otra-clave", text_of(result))

    async def test_a_static_token_is_not_renewed(self):
        config = Config(api_url=API_URL, access_token="token-caducado")
        async with connect(self.server(config)) as client:
            result = await client.call_tool("ver_perfil_trabajador", {"trabajador_id": 7})
        self.assertTrue(result.is_error)
        self.assertIn("FMW_ACCESS_TOKEN caducó", text_of(result))
        self.assertNotIn("token-caducado", text_of(result))
        self.assertEqual(self.fake.calls(*LOGIN), [])


class ReviewsToolTests(ContractTestCase):
    async def test_pages_and_withholds_a_comment_addressed_to_the_assistant(self):
        async with connect(self.server()) as client:
            result = await client.call_tool("ver_resenas_trabajador", {"trabajador_id": 7, "pagina": 1})
        self.assertFalse(result.is_error, text_of(result))
        [request] = self.fake.calls("GET", "/api/orders/workers/7/reviews/")
        self.assertEqual(dict(request.url.params), {"page": "1", "page_size": "5"})
        data = result.structured_content
        self.assertEqual((data["nombre"], data["total_resenas"], data["hay_mas"]), ("Carlos R.", 6, True))
        self.assertEqual([r["calificacion"] for r in data["resenas"]], [5, 1, 4])
        self.assertEqual(data["resenas"][1]["comentario"], WITHHELD_TEXT)
        [notice] = data["avisos"]
        self.assertIn("reseña 2 de esta página", notice)  # where it is in the list, not an internal id
        self.assertNotIn("Marta", text_of(result))  # who wrote a review is not needed
        self.assert_nothing_private(result)

    async def test_last_page_has_no_more(self):
        async with connect(self.server()) as client:
            result = await client.call_tool("ver_resenas_trabajador", {"trabajador_id": 7, "pagina": 2})
        self.assertFalse(result.structured_content["hay_mas"])


class CreateRequestToolTests(ContractTestCase):
    async def create(self, person: Person | None, *, legacy: bool = False, worker_id: int = 7, description: str = DESCRIPTION, server=None):
        async with connect(server or self.server(), person=person, legacy=legacy) as client:
            result = await client.call_tool(
                "crear_solicitud_servicio", {"trabajador_id": worker_id, "descripcion": description}
            )
            return result, client.protocol_version

    async def test_creates_one_order_after_the_person_accepts(self):
        person = Person("accept")
        result, version = await self.create(person)
        self.assertFalse(result.is_error, text_of(result))
        self.assertTrue(version.startswith("2026-"), version)  # the question travels inside the call
        self.assertTrue(result.structured_content["creada"])
        self.assertEqual(result.structured_content["orden"]["estado"], "PENDING")
        [request] = self.fake.calls(*CREATE)
        self.assertEqual(self.fake.body(request), {"worker": 7, "description": DESCRIPTION})
        self.assertNotIn("recommendation_log_id", self.fake.body(request))
        [question] = person.questions
        for expected in ("Carlos R.", "Plomería", "35.000 pesos por hora", DESCRIPTION, "no hace ningún pago"):
            self.assertIn(expected, question)
        self.assertEqual(set(person.schemas[0]["properties"]), {"confirmar"})
        self.assert_nothing_private(result)

    async def test_same_flow_on_a_legacy_connection(self):
        person = Person("accept")
        result, version = await self.create(person, legacy=True)
        self.assertFalse(result.is_error, text_of(result))
        self.assertFalse(version.startswith("2026-"), version)  # server-to-client elicitation request
        self.assertTrue(result.structured_content["creada"])
        self.assertEqual(len(person.questions), 1)
        self.assertEqual(len(self.fake.calls(*CREATE)), 1)

    async def test_no_yes_means_nothing_is_created(self):
        for legacy in (False, True):
            for person, reason in (
                (Person("decline"), "rechazó"),
                (Person("cancel"), "cerró la confirmación"),
                (Person("accept", confirm=False), "no marcó la confirmación"),
            ):
                with self.subTest(legacy=legacy, action=person.action, confirm=person.confirm):
                    result, _ = await self.create(person, legacy=legacy)
                    self.assertFalse(result.is_error, text_of(result))
                    self.assertFalse(result.structured_content["creada"])
                    self.assertIn(reason, result.structured_content["motivo"])
                    self.assertEqual(len(person.questions), 1)
        self.assertEqual(self.fake.calls(*CREATE), [])

    async def test_a_client_that_cannot_ask_cannot_create(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                result, _ = await self.create(None, legacy=legacy)
                self.assertTrue(result.is_error)
                self.assertIn("no puede pedirte confirmación", text_of(result))
        self.assertEqual(self.fake.calls(*CREATE), [])
        self.assertEqual(self.fake.calls("GET", "/api/workers/7/"), [])

    async def test_workers_that_cannot_take_requests_are_refused_before_asking(self):
        for worker_id, expected in ((9, "no está verificado"), (10, "no tiene tarifa"), (999, "No existe un trabajador")):
            with self.subTest(worker_id=worker_id):
                person = Person("accept")
                result, _ = await self.create(person, worker_id=worker_id)
                self.assertTrue(result.is_error)
                self.assertIn(expected, text_of(result))
                self.assertEqual(person.questions, [])
        self.assertEqual(self.fake.calls(*CREATE), [])

    async def test_the_same_request_twice_creates_one_order(self):
        server = self.server()
        person = Person("accept")
        first, _ = await self.create(person, server=server)
        second, _ = await self.create(person, server=server, description=DESCRIPTION.upper())
        self.assertTrue(first.structured_content["creada"])
        self.assertFalse(second.structured_content["creada"])
        self.assertIn("orden 100", second.structured_content["motivo"])
        self.assertEqual(second.structured_content["orden"]["orden_id"], 100)
        self.assertEqual(len(person.questions), 1)  # not asked again
        self.assertEqual(len(self.fake.calls(*CREATE)), 1)

        self.clock.now += 11 * 60  # after the window, it is a new request
        third, _ = await self.create(person, server=server)
        self.assertTrue(third.structured_content["creada"])
        self.assertEqual(len(self.fake.calls(*CREATE)), 2)

    async def test_hidden_characters_never_reach_the_worker(self):
        hidden = DESCRIPTION.replace("agua", "ag" + chr(0x200B) + "ua") + chr(0x202E) + chr(0xE0041)
        person = Person("accept")
        result, _ = await self.create(person, description=hidden)
        self.assertFalse(result.is_error, text_of(result))
        sent = self.fake.body(self.fake.calls(*CREATE)[0])["description"]
        self.assertEqual(sent, DESCRIPTION)
        self.assertIn(DESCRIPTION, person.questions[0])

    async def test_an_api_refusal_is_explained_with_this_servers_names(self):
        self.fake.overrides[CREATE] = httpx2.Response(400, json={"worker": ["No puedes crear una orden para ti mismo."]})
        result, _ = await self.create(Person("accept"))
        self.assertTrue(result.is_error)
        self.assertIn("trabajador_id: No puedes crear una orden para ti mismo.", text_of(result))


class OrderStatusToolTests(ContractTestCase):
    async def test_own_order_without_the_clients_email(self):
        self.fake.orders[100] = self.fake.order_payload(100, 7, DESCRIPTION, status="ACCEPTED")
        async with connect(self.server()) as client:
            result = await client.call_tool("consultar_estado_orden", {"orden_id": 100})
        self.assertFalse(result.is_error, text_of(result))
        data = result.structured_content
        self.assertEqual((data["estado"], data["estado_nombre"], data["trabajador"]), ("ACCEPTED", "Aceptada", "Carlos R."))
        self.assertIn("pago en garantía", data["siguiente_paso"])
        self.assert_nothing_private(result)

    async def test_someone_elses_order_looks_like_a_missing_one(self):
        async with connect(self.server()) as client:
            foreign = await client.call_tool("consultar_estado_orden", {"orden_id": 555})
            missing = await client.call_tool("consultar_estado_orden", {"orden_id": 556})
        self.assertTrue(foreign.is_error and missing.is_error)
        self.assertEqual(text_of(foreign).replace("555", "N"), text_of(missing).replace("556", "N"))


class ConfigTests(SimpleTestCase):
    def test_defaults_to_a_local_backend_without_account(self):
        config = Config.from_env({})
        self.assertEqual(config.api_url, "http://127.0.0.1:8000")
        self.assertFalse(config.has_credentials)

    def test_credentials_only_over_https_or_to_this_machine(self):
        with self.assertRaisesMessage(ConfigError, "HTTPS"):
            Config.from_env({"FMW_API_URL": "http://findmyworker.example", "FMW_EMAIL": "a@b.co", "FMW_PASSWORD": "x"})
        with self.assertRaisesMessage(ConfigError, "HTTPS"):
            Config.from_env({"FMW_API_URL": "http://10.0.0.5:8000", "FMW_ACCESS_TOKEN": "t"})
        for url in ("https://findmyworker.example", "http://127.0.0.1:8000", "http://localhost:8000", "http://[::1]:8000"):
            with self.subTest(url=url):
                Config.from_env({"FMW_API_URL": url, "FMW_EMAIL": "a@b.co", "FMW_PASSWORD": "x"})
        Config.from_env({"FMW_API_URL": "http://findmyworker.example"})  # no credentials, no risk

    def test_rejects_incomplete_or_odd_settings(self):
        bad = (
            {"FMW_EMAIL": "a@b.co"},
            {"FMW_API_URL": "ftp://127.0.0.1"},
            {"FMW_API_URL": "http://user:pass@127.0.0.1"},
            {"FMW_API_URL": "http://127.0.0.1/?x=1"},
            {"FMW_TIMEOUT_S": "rapido"},
            {"FMW_TIMEOUT_S": "0"},
        )
        for env in bad:
            with self.subTest(env=env), self.assertRaises(ConfigError):
                Config.from_env(env)

    def test_secrets_stay_out_of_repr(self):
        config = Config.from_env({"FMW_EMAIL": "a@b.co", "FMW_PASSWORD": "clave-secreta", "FMW_ACCESS_TOKEN": "tok-secreto"})
        self.assertNotIn("clave-secreta", repr(config))
        self.assertNotIn("tok-secreto", repr(config))


class RecentRequestsTests(SimpleTestCase):
    def test_same_worker_and_text_within_the_window(self):
        clock = FakeClock()
        recent = RecentRequests(window_s=600, clock=clock)
        recent.add(7, "Arreglar la fuga del baño", 100)
        self.assertEqual(recent.find(7, "arreglar  la FUGA del bano"), 100)
        self.assertIsNone(recent.find(8, "Arreglar la fuga del baño"))
        clock.now += 601
        self.assertIsNone(recent.find(7, "Arreglar la fuga del baño"))
