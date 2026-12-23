"""The window's page: one inline document, a strict CSP, text only via textContent."""

from __future__ import annotations

import re
from importlib import resources

import pytest

from orchestra.gui import page


def asset(name: str) -> str:
    return (resources.files("orchestra.gui") / "assets" / name).read_text(encoding="utf-8")


def test_the_policy_allows_exactly_our_style_and_script() -> None:
    html = page.build("ru")
    script = re.search(r"<script>(.*)</script>", html, re.DOTALL)
    style = re.search(r"<style>(.*)</style>", html, re.DOTALL)
    assert script is not None
    assert style is not None
    assert script.group(1) == asset("app.js")
    csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html)
    assert csp is not None
    rules = dict(rule.strip().split(" ", 1) for rule in csp.group(1).split(";"))
    assert rules["default-src"] == "'none'"
    assert rules["script-src"] == page.source_hash(script.group(1))
    assert rules["style-src"] == page.source_hash(style.group(1))
    assert rules["connect-src"] == "'none'"
    assert '<html lang="ru">' in html
    assert "{{" not in html
    assert '<html lang="en">' in page.build("de")  # unknown languages fall back


def test_the_script_never_parses_html_or_evaluates_code() -> None:
    # the header comment names what the script avoids; check the code only
    script = "\n".join(
        line for line in asset("app.js").splitlines() if not line.lstrip().startswith("//")
    )
    for forbidden in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
        'setAttribute("on',
    ):
        assert forbidden not in script, forbidden
    assert not re.search(r"\son[a-z]+=", asset("index.html"))  # no inline handlers


def test_plan_card_includes_step_details() -> None:
    script = asset("app.js")
    card = script.split("function questionCard(q)", 1)[1].split("\n}", 1)[0]
    assert "q.steps.map" in card
    assert "s.title" in card and "s.files" in card and "s.details" in card


def _keys(block: str) -> set[str]:
    return set(re.findall(r"(\w+): \"", block))


def test_both_languages_have_every_text() -> None:
    script = asset("app.js")
    english = script[script.index("  en: {") : script.index("  ru: {")]
    russian = script[script.index("  ru: {") : script.index("\n};")]
    assert _keys(english) == _keys(russian)
    used = set(re.findall(r'data-i18n="(\w+)"', asset("index.html")))
    assert used <= _keys(english)
    calls = set(re.findall(r'\bt\("(\w+)"[,)]', script))
    assert calls <= _keys(english)


def test_an_asset_with_a_closing_tag_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    real = page._asset

    def broken(name: str) -> str:
        return real(name) + ("\n// </script>" if name == "app.js" else "")

    monkeypatch.setattr(page, "_asset", broken)
    with pytest.raises(ValueError, match="closing tag"):
        page.build()


def test_lazy_result_and_new_bridge_actions_wired() -> None:
    script = asset("app.js")
    assert '"result"' in script
    assert "resultLoading = false" in script
    assert "resultLoaded" in script
    for call_name in ("race_detail", "race_choose", "estimate", "resume"):
        assert f'"{call_name}"' in script
