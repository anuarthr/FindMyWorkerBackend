"""Shared pieces of the MCP tests: a person who answers confirmations, and an
in-memory MCP client connected to the server (the SDK's own testing approach)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp import Client
from mcp.types import ElicitResult

TOOL_NAMES = {
    "buscar_trabajadores",
    "ver_perfil_trabajador",
    "ver_resenas_trabajador",
    "crear_solicitud_servicio",
    "consultar_estado_orden",
}


class Person:
    """Answers the confirmation like a person in their MCP client would.

    ``action`` is accept, decline or cancel; with accept, ``confirm`` is the
    checkbox. Every question shown is kept in ``questions``.
    """

    def __init__(self, action: str = "accept", confirm: bool = True) -> None:
        self.action = action
        self.confirm = confirm
        self.questions: list[str] = []
        self.schemas: list[dict[str, Any]] = []

    async def __call__(self, context: Any, params: Any) -> ElicitResult:
        self.questions.append(params.message)
        self.schemas.append(params.requested_schema)
        if self.action == "accept":
            return ElicitResult(action="accept", content={"confirmar": self.confirm})
        return ElicitResult(action=self.action)


@asynccontextmanager
async def connect(server: Any, *, person: Person | None = None, legacy: bool = False) -> AsyncIterator[Client]:
    """In-memory connection. ``legacy`` pins the pre-2026-07-28 handshake, where the
    server asks with a server-to-client request; otherwise the client and server pick
    the newest version, where the question travels inside the tool call."""
    kwargs: dict[str, Any] = {}
    if person is not None:
        kwargs["elicitation_callback"] = person
    if legacy:
        kwargs["mode"] = "legacy"
    else:
        kwargs["raise_exceptions"] = True
    async with Client(server, **kwargs) as client:
        yield client


def text_of(result: Any) -> str:
    """Everything the model reads from a tool result."""
    return "\n".join(getattr(block, "text", "") for block in result.content)
