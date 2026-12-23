"""Manual relay: prompt and answer travel through files; a person does the rest."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from orchestra import service
from orchestra.core.config import ManualSettings, Settings, load_config
from orchestra.core.errors import ConfigError, OrchestraError
from orchestra.providers.base import TaskRequest
from orchestra.providers.manual import ManualRelay, extract_json, relay_prompt
from orchestra.schemas import Answer, strict_json_schema


def _relay(tmp_path: Path, answer: str | bytes | None) -> ManualRelay:
    """A relay whose 'human' saves ``answer`` as soon as the prompt is announced."""
    relay_dir = tmp_path / "relay"

    def human(_message: str) -> None:
        if answer is None:
            return
        prompt = next(relay_dir.glob("*.prompt.md"))
        target = prompt.with_name(prompt.name.replace(".prompt.md", ".answer.md"))
        if isinstance(answer, bytes):
            target.write_bytes(answer)
        else:
            target.write_text(answer, encoding="utf-8")

    return ManualRelay(
        ManualSettings(enabled=True),
        relay_dir=relay_dir,
        notify=human,
        poll_s=0.01,
    )


def _request(tmp_path: Path, **kwargs: object) -> TaskRequest:
    return TaskRequest(prompt="What is 2+2?", cwd=tmp_path, **kwargs)  # type: ignore[arg-type]


def test_answer_file_is_returned(tmp_path: Path) -> None:
    result = asyncio.run(_relay(tmp_path, "Four.\n").run(_request(tmp_path)))
    assert result.ok
    assert result.text == "Four."
    assert result.provider == "manual"
    prompts = list((tmp_path / "relay").glob("*.prompt.md"))
    assert [p.read_text(encoding="utf-8") for p in prompts] == ["What is 2+2?"]


def test_notepad_bom_is_ignored(tmp_path: Path) -> None:
    answer = "﻿Четыре".encode()
    result = asyncio.run(_relay(tmp_path, answer).run(_request(tmp_path)))
    assert result.text == "Четыре"


def test_no_answer_times_out(tmp_path: Path) -> None:
    result = asyncio.run(_relay(tmp_path, None).run(_request(tmp_path, timeout_s=0.05)))
    assert not result.ok
    assert result.error == "timeout"
    assert ".answer.md" in (result.error_message or "")


def test_blank_answer_is_invalid(tmp_path: Path) -> None:
    result = asyncio.run(_relay(tmp_path, " \n\n").run(_request(tmp_path)))
    assert result.error == "invalid-output"


def test_write_access_is_refused(tmp_path: Path) -> None:
    relay = _relay(tmp_path, "done")
    result = asyncio.run(relay.run(_request(tmp_path, access="workspace-write")))
    assert result.error == "policy"
    assert not (tmp_path / "relay").exists()


def test_structured_answer_from_a_fenced_reply(tmp_path: Path) -> None:
    payload = {"answer": "4", "confidence": "high", "key_points": [], "risks": []}
    reply = f"Sure! Here it is:\n```json\n{json.dumps(payload)}\n```\nAnything else?"
    schema = strict_json_schema(Answer)
    result = asyncio.run(_relay(tmp_path, reply).run(_request(tmp_path, json_schema=schema)))
    assert result.ok
    assert result.structured == payload
    prompt = next((tmp_path / "relay").glob("*.prompt.md")).read_text(encoding="utf-8")
    assert '"key_points"' in prompt


def test_structured_answer_without_json_is_invalid(tmp_path: Path) -> None:
    schema = strict_json_schema(Answer)
    relay = _relay(tmp_path, "I think it is four.")
    result = asyncio.run(relay.run(_request(tmp_path, json_schema=schema)))
    assert result.error == "invalid-output"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"a": 1}', {"a": 1}),
        ('```json\n{"a": 1}\n```', {"a": 1}),
        ('```\n{"a": 1}\n```', {"a": 1}),
        ('As the docs say [1]:\n```json\n{"a": 1}\n```\n[1] docs', {"a": 1}),
        ('{"b": 2}\n```json\n{"a": 1}\n```', None),
        ('Answer: {"a": {"b": 2}} — done', {"a": {"b": 2}}),
        ("[1, 2]", None),
        ('[{"a": 1}]', None),
        ('"{}"', None),
        ('"text {} text"', None),
        ("[null] {}", None),
        ('["]", {}, "["]', None),
        ("[] {}", None),
        ('[note] {"a": 1} done', {"a": 1}),
        ('First {"a": 1} then {"b": 2}', None),
        ("```json\n{}\n```\n```json\n{}\n```", None),
        ('{"a": 1, "a": 2}', None),
        ('{"a": NaN}', None),
        ('{"a": "}{[]"}', {"a": "}{[]"}),
        ("", None),
        ("no json here", None),
    ],
)
def test_extract_json(text: str, expected: dict[str, object] | None) -> None:
    assert extract_json(text) == expected


def test_plain_prompt_is_passed_unchanged(tmp_path: Path) -> None:
    assert relay_prompt(_request(tmp_path)) == "What is 2+2?"


def test_relay_reports_without_a_binary(tmp_path: Path) -> None:
    relay = _relay(tmp_path, None)
    assert "relay" in asyncio.run(relay.version())
    assert asyncio.run(relay.auth_status()).subscription
    assert [m.id for m in asyncio.run(relay.catalog())] == ["web"]
    assert asyncio.run(relay.quota()) == []
    with pytest.raises(OrchestraError):
        relay.build_run(_request(tmp_path), tmp_path)


# ------------------------------------------------------------------ registry and config
def test_relay_is_off_by_default() -> None:
    assert "manual" not in service.build_providers(Settings())


def test_naming_a_disabled_provider_explains_how_to_enable_it() -> None:
    with pytest.raises(OrchestraError, match=r"\[providers.manual\] enabled = true"):
        service.build_providers(Settings(), only=["manual"])


def test_enabled_relay_lives_in_the_state_dir(tmp_path: Path) -> None:
    settings = Settings.model_validate(
        {"state_dir": str(tmp_path), "providers": {"manual": {"enabled": True}}}
    )
    relay = service.build_providers(settings, only=["manual"])["manual"]
    assert isinstance(relay, ManualRelay)
    assert relay.relay_dir == tmp_path / "relay"


def test_relay_is_never_a_routing_candidate() -> None:
    with pytest.raises(ValueError, match="manual relay cannot be set in config"):
        Settings.model_validate({"routing": {"tiers": {"quick": ["manual"]}}})


def test_repository_cannot_turn_on_the_relay(tmp_path: Path) -> None:
    (tmp_path / ".orchestra.toml").write_text(
        "[providers.manual]\nenabled = true\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError, match=r"providers\.manual"):
        load_config(cwd=tmp_path, config_dir=tmp_path / "config")


def test_doctor_and_status_skip_the_human(tmp_path: Path) -> None:
    relay = _relay(tmp_path, None)
    checks = asyncio.run(service.doctor({"manual": relay}, deep=True))
    assert [(c.name, c.status) for c in checks if c.provider == "manual"] == [("relay", "info")]
    settings = Settings.model_validate({"state_dir": str(tmp_path / "state")})
    with service.open_store(settings) as store:
        assert asyncio.run(service.collect_quota({"manual": relay}, store)) == []
