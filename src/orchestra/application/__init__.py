"""The application layer: every operation the CLI offers, as plain Python calls.

It takes values (no ``argparse``), returns the engines' reports (no printing, no exit
codes) and never touches the terminal, so the window (phase E) and the MCP server
(phase F) call the same code as ``orchestra`` does. See ``docs/architecture.md``.
"""
