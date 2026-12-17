"""``orchestra mcp``: a Model Context Protocol server over stdio (phase F, ADR 0014).

The client (Claude Code, Codex, Cursor, Claude Desktop) starts the server for one
session; it ends with that session. :mod:`orchestra.mcp.tools` holds the tools as plain
async functions on the application layer, so they are testable without the SDK; only
:mod:`orchestra.mcp.server` imports the optional ``mcp`` package.
"""
