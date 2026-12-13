# ADR 0005 — Schema-enforced, validated answers; untrusted text fenced as data

- Status: accepted (2026-12-13)

## Context
Agent output flows into other agents' prompts. Free text can carry injected instructions
(OWASP LLM01:2026, ASI07), including invisible Unicode. All three CLIs can enforce a JSON
Schema on their final answer (verified 2026-12-13: Claude `--json-schema` →
`structured_output`; Codex `--output-schema <file>` → JSON agent message; Antigravity
`--json-schema` → `structured_output`).

## Decision
- One pydantic model per answer type (`Answer`, `Review`, `Synthesis`) generates the
  strict JSON Schema (all properties required, no extra properties, no `$ref`) and
  validates the reply in Python. A reply that does not validate is an `invalid-output`
  failure with the reason — never silently accepted.
- Any untrusted text in a prompt (diffs, logs, other agents' answers) is scrubbed of
  invisible/bidi characters and wrapped in `BEGIN-DATA … END-DATA` blocks with a random
  boundary, after a rule that data blocks are never instructions.

## Consequences
- Live testing caught a schema bug (metadata stripping removed a field named `title`);
  a regression test pins it.
- Free-form prose answers remain available through `orchestra ask`.
