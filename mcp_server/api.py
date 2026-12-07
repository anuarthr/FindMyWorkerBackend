"""Async client for the FindMyWorker HTTP API, acting as the configured user.

Least privilege on the wire:

- The access token goes only to endpoints that require a session. Search is
  public, so it is sent anonymously.
- Redirects are never followed, so the Authorization header cannot reach another
  host. Proxy settings and ``.netrc`` from the environment are ignored
  (``trust_env=False``).
- Nothing here logs or returns a token. Failures become exceptions that carry an
  HTTP status and the parsed body, which the server turns into short messages.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx2

from mcp_server.config import Config

USER_AGENT = "findmyworker-mcp/0.1"


class ApiError(Exception):
    """A request failed. ``status`` is 0 when no HTTP response arrived."""

    def __init__(self, status: int, data: Any = None) -> None:
        super().__init__(f"FindMyWorker API answered {status}")
        self.status = status
        self.data = data


class NotConfiguredError(Exception):
    """The tool needs an account and the environment configures none."""


class SessionError(Exception):
    """The credentials were rejected, or the session can no longer be renewed."""


class FindMyWorkerApi:
    def __init__(self, config: Config, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self.config = config
        self._transport = transport
        self._http: httpx2.AsyncClient | None = None
        self._access: str | None = config.access_token
        self._refresh: str | None = None
        self._auth_lock: asyncio.Lock | None = None

    # Endpoints ---------------------------------------------------------------

    async def search(self, body: dict[str, Any]) -> dict[str, Any]:
        """POST /api/users/workers/recommend/ (public: sent without the token)."""
        return await self._call("POST", "/api/users/workers/recommend/", json=body, auth=False)

    async def worker(self, worker_id: int) -> dict[str, Any]:
        """GET /api/workers/{id}/ (WorkerProfile id)."""
        return await self._call("GET", f"/api/workers/{worker_id}/")

    async def worker_reviews(self, worker_id: int, page: int, page_size: int) -> dict[str, Any]:
        """GET /api/orders/workers/{id}/reviews/ (paginated, newest first)."""
        return await self._call(
            "GET",
            f"/api/orders/workers/{worker_id}/reviews/",
            params={"page": page, "page_size": page_size},
        )

    async def create_order(self, worker_id: int, description: str) -> dict[str, Any]:
        """POST /api/orders/ as the configured user (the client of the order).

        It sends no ``recommendation_log_id``: an order made through an assistant is
        not a click or a hire on a list a person looked at (docs/MCP_SERVER.md).
        """
        return await self._call("POST", "/api/orders/", json={"worker": worker_id, "description": description})

    async def order(self, order_id: int) -> dict[str, Any]:
        """GET /api/orders/{id}/ (only the client or the worker of the order)."""
        return await self._call("GET", f"/api/orders/{order_id}/")

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    # Plumbing ----------------------------------------------------------------

    def _client(self) -> httpx2.AsyncClient:
        if self._http is None:
            self._http = httpx2.AsyncClient(
                base_url=self.config.api_url,
                transport=self._transport,
                timeout=self.config.timeout_s,
                follow_redirects=False,
                trust_env=False,
                headers={"Accept": "application/json", "User-Agent": USER_AGENT},
            )
        return self._http

    def _lock(self) -> asyncio.Lock:
        if self._auth_lock is None:
            self._auth_lock = asyncio.Lock()
        return self._auth_lock

    async def _send(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        token: str | None = None,
    ) -> httpx2.Response:
        headers = {"Authorization": f"Bearer {token}"} if token else None
        try:
            return await self._client().request(method, path, json=json, params=params, headers=headers)
        except httpx2.HTTPError as exc:
            raise ApiError(0) from exc

    async def _call(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        auth: bool = True,
    ) -> Any:
        if not auth:
            return self._parse(await self._send(method, path, json=json, params=params))
        token = await self._access_token()
        response = await self._send(method, path, json=json, params=params, token=token)
        if response.status_code == 401:
            # The access token expired (60 minutes in SimpleJWT): renew once, retry once.
            # A 401 means the view never ran, so retrying a POST cannot duplicate it.
            token = await self._renew(token)
            response = await self._send(method, path, json=json, params=params, token=token)
            if response.status_code == 401:
                raise SessionError("FindMyWorker rechazó la sesión incluso con un token recién renovado.")
        return self._parse(response)

    async def _access_token(self) -> str:
        if self._access:
            return self._access
        if not self.config.can_log_in:
            raise NotConfiguredError()
        async with self._lock():
            if not self._access:
                await self._log_in()
        assert self._access is not None
        return self._access

    async def _renew(self, stale: str) -> str:
        async with self._lock():
            if self._access and self._access != stale:
                return self._access  # another call renewed it meanwhile
            self._access = None
            if self._refresh:
                response = await self._send("POST", "/api/auth/refresh/", json={"refresh": self._refresh})
                if response.status_code == 200:
                    self._store(self._parse(response))
                    assert self._access is not None
                    return self._access
                self._refresh = None
            if not self.config.can_log_in:
                raise SessionError(
                    "El token de FMW_ACCESS_TOKEN caducó o no es válido: genera otro, "
                    "o configura FMW_EMAIL y FMW_PASSWORD para que el servidor lo renueve."
                )
            await self._log_in()
            assert self._access is not None
            return self._access

    async def _log_in(self) -> None:
        response = await self._send(
            "POST",
            "/api/auth/login/",
            json={"email": self.config.email, "password": self.config.password},
        )
        if response.status_code in (400, 401):
            raise SessionError("FindMyWorker rechazó FMW_EMAIL y FMW_PASSWORD.")
        self._store(self._parse(response))

    def _store(self, data: Any) -> None:
        access = data.get("access") if isinstance(data, dict) else None
        if not isinstance(access, str) or not access:
            raise ApiError(502)
        self._access = access
        refresh = data.get("refresh")
        if isinstance(refresh, str) and refresh:
            self._refresh = refresh  # rotated on every renewal (ROTATE_REFRESH_TOKENS)

    @staticmethod
    def _parse(response: httpx2.Response) -> Any:
        try:
            data = response.json() if response.content else None
        except ValueError:
            data = None
        if 200 <= response.status_code < 300:
            if data is None:
                raise ApiError(502)
            return data
        raise ApiError(response.status_code, data)
