"""The plugin is data: keep its manifests, skills and the CLI they call in step."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from orchestra import __version__
from orchestra.cli import _build_parser

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugin"
SKILLS = sorted(path.parent.name for path in (PLUGIN / "skills").glob("*/SKILL.md"))
_NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def _json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(value, dict)
    return value


def _frontmatter(skill: str) -> tuple[dict[str, str], str]:
    text = (
        (PLUGIN / "skills" / skill / "SKILL.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    )
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.DOTALL)
    assert match, f"{skill}: SKILL.md must start with a --- frontmatter block"
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields, match.group(2)


def _commands() -> set[str]:
    parser = _build_parser()
    subparsers = next(a for a in parser._actions if a.dest == "command")
    return set(subparsers.choices or {})


def test_expected_skills() -> None:
    assert SKILLS == ["ask", "council", "doctor", "review", "run", "status"]


def test_marketplace_points_at_the_plugin() -> None:
    market = _json(ROOT / ".claude-plugin" / "marketplace.json")
    [entry] = market["plugins"]
    assert entry["name"] == "orchestra"
    assert (ROOT / entry["source"] / ".claude-plugin" / "plugin.json").is_file()


def test_manifests_for_every_host_agree() -> None:
    claude = _json(PLUGIN / ".claude-plugin" / "plugin.json")
    antigravity = _json(PLUGIN / ".antigravity-plugin" / "plugin.json")
    assert claude == antigravity
    assert claude["name"] == "orchestra"


def test_plugin_version_follows_the_package() -> None:
    """``0.1.0.dev0`` (PEP 440) is ``0.1.0-dev.0`` in SemVer."""
    version = _json(PLUGIN / ".claude-plugin" / "plugin.json")["version"]
    assert version.replace("-dev.", ".dev") == __version__


@pytest.mark.parametrize("skill", SKILLS)
def test_skill_frontmatter(skill: str) -> None:
    fields, body = _frontmatter(skill)
    assert fields["name"] == skill
    assert _NAME.fullmatch(fields["name"])
    assert 20 <= len(fields["description"]) <= 1024
    assert body.strip()


@pytest.mark.parametrize("skill", SKILLS)
def test_skills_only_call_real_commands(skill: str) -> None:
    _, body = _frontmatter(skill)
    used = set(re.findall(r"(?<![\w-])orchestra ([a-z]+)\b", body))
    assert used, f"{skill} never calls orchestra"
    assert used <= _commands()


def test_only_run_is_hidden_from_automatic_invocation() -> None:
    hidden = [s for s in SKILLS if _frontmatter(s)[0].get("disable-model-invocation") == "true"]
    assert hidden == ["run"]


@pytest.mark.parametrize("skill", ["ask", "council", "run"])
def test_task_text_goes_through_stdin(skill: str) -> None:
    _, body = _frontmatter(skill)
    assert "--json -" in body
    assert "stdin" in body.lower() or "<<'" in body
