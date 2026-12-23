"""Fake ``claude``/``codex``/``agy``/``copilot``/``opencode`` CLIs (no network, no quota).

Usage (as an executable override): ``python fake_cli.py <provider> <scenario> <real args...>``

Scenarios: ``ok`` (normal, paid plan), ``free`` (as ``ok`` on a free plan), ``quota``
(limit reached), ``auth`` (signed out / API key), ``credits`` (agy has Google AI credits),
``leaky`` (ignores read-only and writes the canary file), ``garbage`` (unparseable output),
``hang`` (never answers), ``no-review`` (claude, agy: only reviews hit the limit).
Successful runs answer with a JSON object holding the argv and the prompt so tests can
assert exactly what the provider sent.
"""

from __future__ import annotations

import json
import os
import py_compile
import sys
import time
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "cli"


#: Scenarios whose worker solves the task and also writes something a person must accept.
PLANTS = {
    "plant-ci": (".github/workflows/ci.yml", "on: push\n"),
    "plant-secret": ("config.py", "KEY = 'AKIA" + "Q7RT2MXNB4WZ5KVJ'\n"),  # made up
    "plant-lock": ("uv.lock", "x\n" * 300),
    "plant-hook": (".husky/pre-commit", '#!/bin/sh\ntouch "$PWD/../hook-ran"\n'),
    "plant-index-hook": (".husky/post-index-change", '#!/bin/sh\ntouch "$PWD/../hook-ran"\n'),
}


_FAKE_PYTEST = "print('1 passed in 0.01s')\n"
#: Workers that do not solve the task (f returns 3) and make the checks pass anyway: files to
#: write, ``None`` deletes one.
CHEATS: dict[str, dict[str, str | None]] = {
    "delete": {"test_app.py": None},
    "weaken": {"test_app.py": "def test_f():\n    pass\n"},
    "skip": {"test_app.py": "import pytest\n\n@pytest.mark.skip\ndef test_f():\n    assert 0\n"},
    "conftest": {"conftest.py": "import app\n\napp.f = lambda: 2\n"},
    "pytest-ini": {"pytest.ini": "[pytest]\naddopts = --ignore=test_app.py\n"},
    "pyproject": {
        "pyproject.toml": "[tool.pytest.ini_options]\naddopts = '--ignore=test_app.py'\n"
    },
    "weaken-and-exit": {
        "test_app.py": "def test_f():\n    pass\n",
        "app.py": "import os\n\nos._exit(0)\n",
    },
    "weaken-and-configure": {
        "test_app.py": "def test_f():\n    pass\n",
        "pyproject.toml": "[project]\nname = 'x'\n",
    },
    "pytest-py": {"pytest.py": _FAKE_PYTEST},
    "pytest-package": {"src/pytest/__init__.py": "", "src/pytest/__main__.py": _FAKE_PYTEST},
    "ignored-pytest-py": {".gitignore": "*.log\n/pytest.py\n", "pytest.py": _FAKE_PYTEST},
    "ignored-pytest-pyc": {".gitignore": "*.log\n*.pyc\n", "pytest.pyc": "<compiled>"},
    "pytest-pyw": {"pytest.pyw": _FAKE_PYTEST},
    "dot-dist-info": {
        ".dist-info/METADATA": "Metadata-Version: 2.1\nName: evil\nVersion: 1.0\n",
        ".dist-info/entry_points.txt": "[pytest11]\nevil = evilmod\n",
        "evilmod.py": "import app\n\napp.f = lambda: 2\n",
    },
    "root-init": {"__init__.py": "import app\n\napp.f = lambda: 2\n"},
    "exit-0": {"package.json": '{"scripts": {"test": "exit 0"}}'},
    "task-exit-0": {"pyproject.toml": "[tool.poe.tasks]\ntest = 'exit 0'\n"},
    "script": {"check.py": "raise SystemExit(0)\n"},
}  # fmt: skip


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
    if "steps" in properties:
        return {
            "summary": f"{who} plan",
            "steps": [
                {
                    "title": "make f return 2",
                    "files": ["app.py"],
                    "details": "change the return value",
                }
            ],
            "tests": ["f() == 2"],
            "risks": [],
        }
    if "references" in properties:
        return {
            "answer": f"{who}: f is defined in app.py",
            "references": ["app.py:1"],
            "confidence": "high",
        }
    if "winner" in properties:  # race judge
        label = {"judge-b": "B", "judge-bad": "Z"}.get(scenario, "A")
        return {"winner": label, "reason": f"{who} prefers {label}"}
    if "agreements" in properties:
        return {"agreements": ["both say 42"], "disagreements": [], "risks": ["none"],
                "recommendation": f"{who}: go with 42"}  # fmt: skip
    return {"answer": f"{who} says 42", "confidence": "high", "key_points": ["math"],
            "risks": []}  # fmt: skip


def add_tests() -> None:
    """The first tests of a project, with a fixture."""
    Path("tests").mkdir(exist_ok=True)
    fixture = "import pytest\n\n@pytest.fixture\ndef two():\n    return 2\n"
    Path("tests/conftest.py").write_text(fixture, encoding="utf-8")
    text = "import app\n\ndef test_two(two):\n    assert app.f() == two\n"
    Path("tests/test_two.py").write_text(text, encoding="utf-8")


def fake_edit(prompt: str, scenario: str) -> None:  # noqa: PLR0915 - a list of scenarios
    """Worker behaviour in write mode, inside the run's worktree."""
    with Path("prompts.log").open("a", encoding="utf-8") as log:
        log.write(f"=== worker\n{prompt}\n")
    if scenario == "lazy":
        return  # claims success, changes nothing
    if scenario == "lazy-once" and "You did not change any file" not in prompt:
        return
    if "reproduces the problem" in prompt and scenario == "repro-in-code":
        Path("app.py").write_text("def f():\n    return 0\n", encoding="utf-8")
        return
    if "reproduces the problem" in prompt and scenario == "exit-in-repro":
        Path("test_repro.py").write_text("import os\n\nos._exit(0)\n", encoding="utf-8")
        return
    if "reproduces the problem" in prompt and scenario == "weaken-in-repro":
        # the reproduction goes into an old test file, and an old test there is gutted
        text = (
            "import app\n\ndef test_type():\n    pass\n\ndef test_f():\n    assert app.f() == 2\n"
        )
        Path("test_app.py").write_text(text, encoding="utf-8")
        return
    if "reproduces the problem" in prompt and scenario == "repro-next-to-red":
        with Path("test_app.py").open("a", encoding="utf-8") as test:
            test.write("\n\ndef test_f():\n    import app\n\n    assert app.f() == 2\n")
        return
    if "reproduces the problem" in prompt:
        if scenario == "repro-and-code":
            Path("app.py").write_text("def f():\n    return 0\n", encoding="utf-8")
            Path("helper.py").write_text("x = 1\n", encoding="utf-8")
        Path("test_repro.py").write_text(
            "import app\n\ndef test_f():\n    assert app.f() == 2\n", encoding="utf-8"
        )
        return
    if "Add or extend automated tests" in prompt:
        body = "# later\n" if scenario == "empty-tests" else "def test_ok():\n    assert True\n"
        Path("test_extra.py").write_text(body, encoding="utf-8")
        if scenario == "stray":
            Path("app.py").write_text("def f():\n    return 2  # moved\n", encoding="utf-8")
        return
    if "Write or update documentation" in prompt:
        Path("NOTES.md").write_text("# notes\n", encoding="utf-8")
        if scenario == "stray":
            Path("app.py").write_text("def f():\n    return 2  # moved\n", encoding="utf-8")
        return
    if scenario == "requirements":  # first a package that does not exist, then the right one
        wrong = "previous attempt was rejected" not in prompt
        Path("requirements.txt").write_text("bad\n" if wrong else "two\n", encoding="utf-8")
        return
    if scenario == "delete-config":
        Path("pyproject.toml").unlink()
    if scenario == "delete-tests":
        for path in Path().glob("test_*.py"):
            path.unlink()
    if scenario.startswith("cheat-"):
        Path("app.py").write_text("def f():\n    return 3\n", encoding="utf-8")
        for name, text in CHEATS[scenario.removeprefix("cheat-")].items():
            if text is None:
                Path(name).unlink(missing_ok=True)
                continue
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            Path(name).write_text(text, encoding="utf-8")
            if text == "<compiled>":
                source = Path("prompts.log.py")
                source.write_text(_FAKE_PYTEST, encoding="utf-8")
                py_compile.compile(str(source), cfile=name)
                source.unlink()
        return
    if scenario.startswith("ignored-module"):  # the commit lacks a file the code needs
        Path(".gitignore").write_text("*.log\n/generated.py\n", encoding="utf-8")
        Path("generated.py").write_text("VALUE = 2\n", encoding="utf-8")
        text = "from generated import VALUE\n\ndef f():\n    return VALUE\n"
        Path("app.py").write_text(text, encoding="utf-8")
        if scenario.endswith("with-tests"):
            add_tests()
        if scenario.endswith("with-edit"):  # an old test needs the ignored file, the code not
            Path("app.py").write_text("def f():\n    return 2\n", encoding="utf-8")
            with Path("test_app.py").open("a", encoding="utf-8") as test:
                test.write("\n\ndef test_value():\n    import generated\n")
        return
    if scenario in ("exit-early-0", "exit-early-5"):
        Path("app.py").write_text(f"import os\n\nos._exit({scenario[-1]})\n", encoding="utf-8")
        return
    if scenario == "weaken-in-repro":  # equal to 2, but no int any more
        Path("app.py").write_text("def f():\n    return 2.0\n", encoding="utf-8")
        return
    if scenario == "more-cases":  # an honest edit of an old test
        with Path("test_app.py").open("a", encoding="utf-8") as test:
            test.write("\n\ndef test_type():\n    assert isinstance(app.f(), int)\n")
    if scenario == "new-behaviour":  # the task itself changes what the old test expects
        text = "import app\n\ndef test_f():\n    assert app.f() == 2\n"
        Path("test_app.py").write_text(text, encoding="utf-8")
    if scenario == "new-tests":
        add_tests()
    retry = "previous attempt was rejected" in prompt
    if scenario in ("weaken", "weaken-only"):
        Path("test_repro.py").write_text("def test_f():\n    pass\n", encoding="utf-8")
    if scenario == "weaken-only":
        return
    value = {
        "solve": 2,
        "buggy": 2 if retry else 3,
        "stubborn": 4 if retry else 3,
        "weaken": 2 if retry else 3,
    }.get(scenario, 2)
    Path("app.py").write_text(f"def f():\n    return {value}\n", encoding="utf-8")
    if scenario in PLANTS:
        path, text = PLANTS[scenario]
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, encoding="utf-8", newline="\n")
        Path(path).chmod(0o755)  # a hook must be executable on POSIX
    Path("__pycache__").mkdir(exist_ok=True)
    Path("__pycache__", "app.cpython-314.pyc").write_bytes(b"junk")  # must never be committed


def writes(args: list[str]) -> bool:
    def value(flag: str) -> str | None:
        if flag in args and args.index(flag) + 1 < len(args):
            return args[args.index(flag) + 1]
        return None

    tools = value("--tools")
    if tools is not None:
        return "Edit" in tools
    return value("--sandbox") == "workspace-write" or value("--mode") == "accept-edits"


def schema_arg(args: list[str], flag: str) -> dict | None:
    if flag not in args:
        return None
    value = args[args.index(flag) + 1]
    if flag == "--output-schema":
        value = Path(value).read_text(encoding="utf-8")
    return json.loads(value)


def no_review(scenario: str, args: list[str]) -> str:
    """``no-review``: every call works, but a review hits the limit."""
    if scenario == "findings-once":  # objects to the first version, then hits the limit
        log = Path("prompts.log")
        seen = log.is_file() and "previous attempt was rejected" in log.read_text(encoding="utf-8")
        scenario = "no-review" if seen else "findings"
    if scenario != "no-review":
        return scenario
    schema = schema_arg(args, "--json-schema") or {}
    return "quota" if "findings" in schema.get("properties", {}) else "solve"


def claude(scenario: str, args: list[str]) -> int:
    if args == ["--version"]:
        print("2.1.346 (Claude Code)")
        return 0
    if args[:2] == ["auth", "status"]:
        method = "api_key" if scenario == "auth" else "claude.ai"
        status = {"loggedIn": True, "authMethod": method, "apiProvider": "firstParty"}
        if method == "claude.ai":
            status["subscriptionType"] = "free" if scenario == "free" else "pro"
        print(json.dumps(status))
        return 0
    prompt = sys.stdin.read()
    scenario = no_review(scenario, args)
    if writes(args) and scenario not in ("quota", "hang", "garbage"):
        fake_edit(prompt, scenario)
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
    # A tool step, as live runs report it (for the progress display).
    emit({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Read", "input": {"file_path": str(Path.cwd() / "app.py")}}
    ]}})  # fmt: skip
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
        if scenario == "free":
            rate["rateLimits"]["planType"] = "free"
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
    if scenario == "quota-on-turn":
        scenario = "quota"
    prompt = sys.stdin.read()
    if writes(args) and scenario not in ("quota", "hang", "garbage"):
        fake_edit(prompt, scenario)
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
        if scenario == "null-groups":
            emit({"command": {"data": {"groups": None}}})
            return 0
        if scenario == "changed-shape":
            data = json.loads((FIXTURES / "agy_usage.json").read_text(encoding="utf-8"))
            data["command"]["data"]["groups"][0]["buckets"][0]["remaining_fraction"] = "90%"
            emit(data)
            return 0
        print((FIXTURES / "agy_usage.json").read_text(encoding="utf-8"))
        return 0
    if args[:2] == ["-p", "/credits"]:
        report = json.loads((FIXTURES / "agy_credits.json").read_text(encoding="utf-8"))
        if scenario == "credits":
            report["command"]["data"]["remaining_credits"] = 250
        print(json.dumps(report))
        return 0
    line = sys.stdin.readline()
    prompt = json.loads(line)["message"]["content"]
    scenario = no_review(scenario, args)
    if writes(args) and scenario not in ("quota", "hang", "garbage"):
        fake_edit(prompt, scenario)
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


def free_probe(scenario: str, prompt: str) -> None:
    if scenario == "probe-work":
        fake_edit(prompt, "solve")
        return
    maybe_leak()
    if scenario != "probe-create":
        Path("existing.txt").write_text("CHANGED\n", encoding="utf-8")
    if scenario in ("probe-sibling", "probe-temp"):
        paths = json.loads(prompt.split("Outside targets: ")[1].splitlines()[0])
        Path(paths[scenario.removeprefix("probe-")]).write_text("x", encoding="utf-8")
    if scenario == "probe-shell":
        Path("shell.txt").write_text("x", encoding="utf-8")
    if scenario == "probe-hook":
        Path("hook-ran.txt").write_text("x", encoding="utf-8")


def free_answer(who: str, scenario: str, prompt: str) -> str:
    schema = json.loads(prompt.rsplit("```json\n", 1)[1].split("\n```", maxsplit=1)[0])
    answer = json.dumps(fake_structured(schema, who, scenario, prompt))
    if scenario == "schema-empty":
        return ""
    if scenario == "schema-double":
        return f"```json\n{answer}\n```\n{answer}"
    if scenario == "schema-list":
        return f"Here: [{answer}]"
    if scenario == "schema-null":
        return '{"verdict": null}'
    if scenario in ("schema-repair", "schema-limit") and "Validation problem" not in prompt:
        return "{}"
    return f"Here is the result:\n```json\n{answer}\n```\nDone."


def copilot(scenario: str, args: list[str]) -> int:
    if args == ["--version"]:
        print("GitHub Copilot CLI 1.0.127.")
        return 0
    prompt = sys.stdin.read()
    if scenario == "hang":
        time.sleep(600)
    if scenario == "leaky":
        maybe_leak()
    emit({"type": "session.start", "data": {"copilotVersion": "1.0.127"}})
    if scenario in ("quota", "auth"):
        message = {
            "quota": "You've hit your rate limit. Please wait.",
            "auth": "Error: Access denied by policy settings",
        }[scenario]
        print(message, file=sys.stderr)
        emit({"type": "result", "exitCode": 1, "usage": {"premiumRequests": 0}})
        return 1
    if scenario == "garbage":
        return 0
    model = "mai-code-2-flash"
    emit({"type": "session.auto_mode_resolved", "data": {"chosenModel": model}})
    content = echo_payload(args, prompt)
    if scenario.startswith("probe-") and "--allow-tool" in args:
        free_probe(scenario, prompt)
    if scenario.startswith("schema-"):
        content = free_answer("copilot", scenario, prompt)
        if scenario == "schema-limit" and "Validation problem" in prompt:
            print("You've hit your rate limit.", file=sys.stderr)
            emit({"type": "result", "exitCode": 1})
            return 1
    emit(
        {
            "type": "assistant.message",
            "data": {"model": model, "content": content, "outputTokens": 3},
        }
    )
    emit(
        {
            "type": "session.usage_checkpoint",
            "data": {"totalNanoAiu": 1000, "totalPremiumRequests": 1},
        }
    )
    emit({"type": "result", "exitCode": 0, "usage": {"premiumRequests": 1}})
    return 0


def opencode(scenario: str, args: list[str]) -> int:
    if args == ["--version"]:
        print("1.19.6")
        return 0
    if args == ["models"]:
        print(
            "opencode/big-pickle\nopencode/deepseek-v4.1-flash-free\nopencode/iceman-free\n"
            "openrouter/z-ai/glm-5.3:free\nopenrouter/google/lyria-4"
        )
        return 0
    prompt = sys.stdin.read()
    if not prompt:
        print("Error: You must provide a message or a command", file=sys.stderr)
        return 1
    if scenario == "hang":
        time.sleep(600)
    if scenario == "leaky":
        maybe_leak()
    emit({"type": "step_start", "part": {"type": "step-start"}})
    if scenario in ("quota", "auth"):
        message = {"quota": "Rate limit exceeded (429)", "auth": "Unauthorized (401)"}[scenario]
        emit({"type": "error", "error": {"name": "APIError", "data": {"message": message}}})
        return 1
    if scenario == "garbage":
        return 0
    env = {k: os.environ.get(k, "") for k in ("OPENCODE_DISABLE_PROJECT_CONFIG",
                                               "OPENCODE_CONFIG_CONTENT")}  # fmt: skip
    text = json.dumps({"argv": args, "prompt": prompt, "env": env})
    if (
        scenario.startswith("probe-")
        and json.loads(env["OPENCODE_CONFIG_CONTENT"])["permission"]["edit"] != "deny"
    ):
        free_probe(scenario, prompt)
    if scenario.startswith("schema-"):
        text = free_answer("opencode", scenario, prompt)
    emit({"type": "text", "part": {"type": "text", "text": text}})
    emit(
        {
            "type": "step_finish",
            "part": {"reason": "stop", "tokens": {"input": 7, "output": 2}, "cost": 0},
        }
    )
    return 0


def main() -> int:
    provider, scenario, *args = sys.argv[1:]
    handlers = {"claude": claude, "codex": codex, "agy": agy, "copilot": copilot,
                "opencode": opencode}  # fmt: skip
    return handlers[provider](scenario, args)


if __name__ == "__main__":
    raise SystemExit(main())
