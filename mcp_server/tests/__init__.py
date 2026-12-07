"""Tests of the MCP server.

They need requirements-mcp.txt. Without it the whole package is reported as
skipped, so ``manage.py test`` still runs for someone who only installed
requirements.txt. CI sets MCP_TESTS_REQUIRED=1, which turns the missing
dependency into an error instead of a skip.
"""

import os
import unittest

try:
    import httpx2  # noqa: F401
    import mcp  # noqa: F401
except ImportError as exc:
    if os.environ.get("MCP_TESTS_REQUIRED") == "1":
        raise
    raise unittest.SkipTest(
        f"mcp_server: install requirements-mcp.txt to run these tests ({exc.name} is missing)"
    ) from exc
