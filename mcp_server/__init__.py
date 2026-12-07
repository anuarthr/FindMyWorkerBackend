"""FindMyWorker MCP server.

Lets any MCP client search workers, read a worker's profile and reviews, create a
service request (only after the person confirms it in their client) and check the
status of an order. It talks to the backend through its public HTTP API with the
user's own JWT, so it has no database credentials and no Django settings.

Run it with ``python -m mcp_server`` (stdio transport). See docs/MCP_SERVER.md.

This module imports nothing on purpose: Django's test discovery walks into the
package, and it must be able to do so when the optional ``mcp`` dependency
(requirements-mcp.txt) is not installed.
"""
