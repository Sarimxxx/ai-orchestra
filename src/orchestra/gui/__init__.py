"""The Windows window: ``orchestra app`` (phase E, ADR 0013).

A pywebview (WebView2) window shows one inline HTML page; JavaScript calls the
:class:`~orchestra.gui.bridge.Bridge` through pywebview's ``js_api``. No HTTP server
and no open port. The window calls the same application layer as the CLI, on a
background asyncio loop (:mod:`orchestra.gui.host`), and only this package's
``window`` module imports pywebview, so everything else is testable without it.
"""
