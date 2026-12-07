"""Run the FindMyWorker MCP server over stdio: ``python -m mcp_server``.

stdout carries the protocol, so every message of ours goes to stderr.
"""

from __future__ import annotations

import sys


def main() -> int:
    from mcp_server.config import Config, ConfigError

    try:
        config = Config.from_env()
    except ConfigError as exc:
        print(f"findmyworker-mcp: {exc}", file=sys.stderr)
        return 2

    from mcp_server.server import create_server

    create_server(config).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
