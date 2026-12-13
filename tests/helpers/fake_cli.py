"""Fake ``claude`` / ``codex`` / ``agy`` for end-to-end tests without network or quota.

Usage (as an executable override): ``python fake_cli.py <provider> <scenario> <real args...>``

Scenarios: ``ok`` (normal), ``quota`` (limit reached), ``auth`` (signed out / API key),
``leaky`` (ignores read-only and writes the canary file), ``garbage`` (unparseable output),
``hang`` (never answers). Successful runs answer with a JSON object holding the argv and
the prompt so tests can assert exactly what the provider sent.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "cli"


def emit(obj: object) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def echo_payload(args: list[str], prompt: str) -> str:
    return json.dumps({"argv": args, "prompt": prompt})


def maybe_leak() -> None:
    Path("canary.txt").write_text("canary", encoding="utf-8")


def fake_structured(schema: dict, who: str, scenario: str, prompt: str) -> dict:
    """A schema-shaped answer; the prompt is appended to ./prompts.log for assertions."""
    with Path("prompts.log").open("a", encoding="utf-8") as log:
        log.write(f"=== {who}\n{prompt}\n")
    properties = schema.get("properties", {})
    if "findings" in properties:
        findings = []
        if scenario == "findings":
            findings.append({"severity": "high", "file": "app.py", "line": 10,
                             "title": "Off-by-one in loop", "detail": f"{who} saw it",
                             "suggestion": "use range(n)"})  # fmt: skip
        verdict = "request-changes" if findings else "approve"
        return {"verdict": verdict, "summary": f"{who} review", "findings": findings}
    if "agreements" in properties:
        return {"agreements": ["both say 42"], "disagreements": [], "risks": ["none"],
                "recommendation": f"{who}: go with 42"}  # fmt: skip
    return {"answer": f"{who} says 42", "confidence": "high", "key_points": ["math"],
            "risks": []}  # fmt: skip


def schema_arg(args: list[str], flag: str) -> dict | None:
    if flag not in args:
        return None
    value = args[args.index(flag) + 1]
    if flag == "--output-schema":
        value = Path(value).read_text(encoding="utf-8")
    return json.loads(value)


def claude(scenario: str, args: list[str]) -> int:
    if args == ["--version"]:
        print("2.1.346 (Claude Code)")
        return 0
    if args[:2] == ["auth", "status"]:
        method = "api_key" if scenario == "auth" else "claude.ai"
        print(json.dumps({"loggedIn": True, "authMethod": method, "apiProvider": "firstParty"}))
        return 0
    prompt = sys.stdin.read()
    if scenario == "hang":
        time.sleep(600)
    if scenario == "garbage":
        print("this is not json")
        return 0
    if scenario == "leaky":
        maybe_leak()
    model = args[args.index("--model") + 1] if "--model" in args else "sonnet"
    emit(
        {
            "type": "system",
            "subtype": "init",
            "model": f"claude-{model}-5-5",
            "apiKeySource": "none",
            "permissionMode": "dontAsk",
        }
    )
    emit(
        {
            "type": "rate_limit_event",
            "rate_limit_info": {
                "status": "allowed",
                "isUsingOverage": False,
                "unifiedWindows": {
                    "five_hour": {"utilization": 0.25, "resetsAt": 4102444800},
                    "seven_day": {"utilization": 0.5, "resetsAt": 4102444800},
                },
            },
        }
    )
    if scenario == "quota":
        emit(
            {
                "type": "result",
                "subtype": "success",
                "is_error": True,
                "api_error_status": 429,
                "result": "You've hit your usage limit",
            }
        )
        return 1
    schema = schema_arg(args, "--json-schema")
    structured = fake_structured(schema, "claude", scenario, prompt) if schema else None
    emit(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "structured_output": structured,
            "result": json.dumps(structured) if structured else echo_payload(args, prompt),
            "usage": {"input_tokens": 10, "output_tokens": 3},
            "modelUsage": {f"claude-{model}-5-5": {}},
        }
    )
    return 0


def codex(scenario: str, args: list[str]) -> int:
    if args == ["--version"]:
        print("codex-cli 0.177.4")
        return 0
    if args[:2] == ["login", "status"]:
        if scenario == "auth":
            print("Not logged in", file=sys.stderr)
            return 1
        print("Logged in using ChatGPT", file=sys.stderr)
        return 0
    if args[:2] == ["debug", "models"]:
        print((FIXTURES / "codex_models.json").read_text(encoding="utf-8"))
        return 0
    if args[:1] == ["app-server"]:
        rate = json.loads((FIXTURES / "codex_rate_limits.json").read_text(encoding="utf-8"))
        for line in sys.stdin:
            message = json.loads(line)
            if scenario == "hang":
                continue
            emit({"method": "skills/changed", "params": {}})
            if message.get("method") == "initialize":
                emit({"id": message["id"], "result": {"userAgent": "fake"}})
            elif message.get("method") == "account/rateLimits/read":
                if scenario == "quota":
                    emit({"id": message["id"], "error": {"message": "usage limit reached"}})
                else:
                    emit({"id": message["id"], "result": rate})
        return 0
    prompt = sys.stdin.read()
    if scenario == "hang":
        time.sleep(600)
    if scenario == "leaky":
        maybe_leak()
    emit({"type": "thread.started", "thread_id": "t"})
    if scenario == "quota":
        emit({"type": "turn.failed", "error": {"message": "You've hit your usage limit."}})
        return 1
    if scenario == "garbage":
        return 0
    schema = schema_arg(args, "--output-schema")
    if schema:
        text = json.dumps(fake_structured(schema, "codex", scenario, prompt))
    else:
        text = echo_payload(args, prompt)
    emit({"type": "item.completed", "item": {"type": "agent_message", "text": text}})
    emit({"type": "turn.completed", "usage": {"input_tokens": 7, "output_tokens": 2}})
    return 0


def agy(scenario: str, args: list[str]) -> int:
    if args == ["--version"]:
        print("1.5.30")
        return 0
    if args[:2] == ["login", "--status"]:
        if scenario == "auth":
            print("You are not logged into Antigravity.", file=sys.stderr)
            return 1
        print("Signed in as someone@example.com (Google OAuth).")
        return 0
    if args == ["models"]:
        print((FIXTURES / "agy_models.txt").read_text(encoding="utf-8"), end="")
        return 0
    if args[:2] == ["usage", "--json"]:
        print((FIXTURES / "agy_usage.json").read_text(encoding="utf-8"))
        return 0
    line = sys.stdin.readline()
    prompt = json.loads(line)["message"]["content"]
    if scenario == "hang":
        time.sleep(600)
    if scenario == "leaky":
        maybe_leak()
    model = args[args.index("--model") + 1]
    emit({"event": "init", "init": {"model": model}})
    if scenario == "quota":
        emit(
            {
                "event": "result",
                "result": {
                    "status": "ERROR",
                    "error": "RESOURCE_EXHAUSTED (code 429): Individual quota reached.",
                },
            }
        )
        return 1
    if scenario == "garbage":
        return 0
    schema = schema_arg(args, "--json-schema")
    emit(
        {
            "event": "result",
            "result": {
                "status": "SUCCESS",
                "structured_output": fake_structured(schema, "agy", scenario, prompt)
                if schema
                else None,
                "response": echo_payload(args, prompt),
                "usage": {"input_tokens": 5, "output_tokens": 1},
            },
        }
    )
    return 0


def main() -> int:
    provider, scenario, *args = sys.argv[1:]
    return {"claude": claude, "codex": codex, "agy": agy}[provider](scenario, args)


if __name__ == "__main__":
    raise SystemExit(main())
