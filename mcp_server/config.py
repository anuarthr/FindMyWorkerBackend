"""Configuration of the MCP server, read from environment variables.

A stdio MCP server gets its credentials from the environment its client starts it
with (MCP authorization spec). The variables:

- ``FMW_API_URL``: base URL of the backend (default ``http://127.0.0.1:8000``).
- ``FMW_EMAIL`` and ``FMW_PASSWORD``: the account the server acts for. It logs in
  with them and renews the access token when it expires.
- ``FMW_ACCESS_TOKEN``: alternative to email and password, a short-lived access
  token (it is not renewed).
- ``FMW_TIMEOUT_S``: timeout of each HTTP request, in seconds (default 15).

Credentials only travel over HTTPS or to a backend on this machine.
"""

from __future__ import annotations

import ipaddress
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit

DEFAULT_API_URL = "http://127.0.0.1:8000"
DEFAULT_TIMEOUT_S = 15.0


class ConfigError(ValueError):
    """The environment does not describe a usable and safe configuration."""


def is_local_host(host: str) -> bool:
    """True for ``localhost`` and loopback addresses (127.0.0.0/8, ::1)."""
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@dataclass(frozen=True)
class Config:
    api_url: str = DEFAULT_API_URL
    email: str | None = None
    password: str | None = field(default=None, repr=False)
    access_token: str | None = field(default=None, repr=False)
    timeout_s: float = DEFAULT_TIMEOUT_S

    @property
    def has_credentials(self) -> bool:
        return bool(self.access_token or (self.email and self.password))

    @property
    def can_log_in(self) -> bool:
        return bool(self.email and self.password)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Config:
        env = os.environ if env is None else env
        raw_timeout = (env.get("FMW_TIMEOUT_S") or "").strip()
        try:
            timeout_s = float(raw_timeout) if raw_timeout else DEFAULT_TIMEOUT_S
        except ValueError:
            raise ConfigError("FMW_TIMEOUT_S debe ser un número de segundos") from None
        config = cls(
            api_url=(env.get("FMW_API_URL") or DEFAULT_API_URL).strip().rstrip("/"),
            email=(env.get("FMW_EMAIL") or "").strip() or None,
            password=env.get("FMW_PASSWORD") or None,
            access_token=(env.get("FMW_ACCESS_TOKEN") or "").strip() or None,
            timeout_s=timeout_s,
        )
        config.validate()
        return config

    def validate(self) -> None:
        parts = urlsplit(self.api_url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ConfigError(
                "FMW_API_URL debe ser una URL http(s) completa, por ejemplo http://127.0.0.1:8000"
            )
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ConfigError("FMW_API_URL no puede llevar usuario, contraseña, consulta ni fragmento")
        if bool(self.email) != bool(self.password):
            raise ConfigError("FMW_EMAIL y FMW_PASSWORD se configuran juntas")
        if not 1 <= self.timeout_s <= 120:
            raise ConfigError("FMW_TIMEOUT_S debe estar entre 1 y 120 segundos")
        if self.has_credentials and parts.scheme == "http" and not is_local_host(parts.hostname):
            raise ConfigError(
                "Las credenciales solo se envían por HTTPS o a un backend de esta máquina "
                "(localhost); cambia FMW_API_URL a https://"
            )
