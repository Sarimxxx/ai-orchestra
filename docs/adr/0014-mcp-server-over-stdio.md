# ADR 0014 — An MCP server over stdio, started by the client

- Status: accepted (2026-12-17)
- Extends: [ADR 0008](0008-plugins-and-manual-relay.md) (plugins), [ADR 0013](0013-window-without-a-server.md) (one application layer)
- Keeps: invariant 4 (whole tasks, not a proxy), invariant 7 (no daemon or server mode)

## Context
Phase 15 (F) lets an agent the user already works in (Claude Code, Codex, Cursor,
Claude Desktop) hand a question to the other vendors: "ask Codex", "council on this
design", "review my diff with a critic from another vendor". The plugin skills of ADR 0008
do this by shelling out to `orchestra`, which only works in clients that run shell
commands and returns text the agent has to parse. The Model Context Protocol is the
common way these clients take tools, with typed arguments and structured results.

## Decision

### Shape
- `orchestra mcp` speaks MCP over **stdio only**. The client starts it as a child
  process for one session and it ends with that session: no port, no HTTP transport,
  no background service, so invariant 7 holds. The server is built on the official MCP
  Python SDK (`mcp` 2.x, `MCPServer`), the optional extra `[mcp]`; only `mcp/server.py`
  imports it, everything else is testable without it.
- Tools: `ask`, `council`, `review` (start agents, read-only) and `status`, `route`
  (start no agent). They call the same application layer as the CLI and the window
  (`application.queries`, `application.status`, `autoroute.make_router`): no second
  implementation. Runs are recorded like CLI runs, so `orchestra history` shows them.
- No tool edits files, commits or merges. Write runs (`run`, `fix`, `feature`) need the
  human-in-the-loop cards of the CLI or the window; an MCP client cannot be trusted to
  show them to a person, so they stay out until a later ADR decides how.

### Safety
- **Recursion:** every agent-starting tool calls `refuse_nested`, so an agent that
  ai-orchestra launched (`ORCHESTRA_DEPTH > 0`) and that has this server configured gets
  a tool error instead of a nested run that spends the quota twice. A client may start
  its servers with a filtered environment, so the variable is not enough: before any
  agent starts, the tool also walks its own parent processes (PID plus start time, so a
  reused PID never matches) and refuses when one of them owns a run that is still
  running (`application.runs.refuse_inside_run`). Where start times are unknown (macOS)
  only the variable guards.
- **Host:** the server marks itself a long-lived host (`owner.become_host`), so
  `orchestra cancel` on one of its runs asks that run to stop and never kills the server
  and with it the client's other calls.
- **Quota:** routing, reserves, budgets and `allow_paid` apply exactly as in the CLI
  (invariant 2). `status` and `route` let the calling agent see the pools before it
  spends anything.
- **Folder:** `cwd` defaults to the folder the client started the server in. A `cwd`
  argument must be an existing folder; the agents run read-only there.
- **Output:** agent text reaches the caller through the same cleaning as the window
  (`gui.views.text`): no terminal escapes or control characters. The calling model
  should treat it as data from another model; the tool descriptions say so.
- **stdout is the wire:** nothing in the server prints; logging goes to stderr.
- **Credentials:** none pass through the server (invariant 3); each CLI uses its own login.

## Consequences
- An agent can get a second opinion from another vendor in one tool call, with the
  same quota rules and history as the CLI.
- Long tools (a council takes minutes) report progress notifications (`agent: step`),
  which keep clients that reset their timeout on progress from giving up.
- The SDK pulls in more packages (starlette, uvicorn, httpx); they stay in the `[mcp]`
  extra and the core install stays at one dependency.
