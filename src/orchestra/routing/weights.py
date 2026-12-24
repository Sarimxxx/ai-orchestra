"""Prior relative costs per model, used until real measurements exist.

Vendors publish no absolute quotas (research 2026-12-13), so these are *relative* priors
inside a provider's pool: 1.0 ≈ one standard task on Codex GPT-6.2 Sol. Sources: OpenAI
credit rate card (Luna ≈ 1/20 of Sol, Terra ≈ 1/2, 6.2 Astra ≈ 4x, 6.3 Astra ≈ 1/3 of 6.2
Astra on Business), Anthropic API price ratios (Haiku ≪ Sonnet = 1/2 Opus), Antigravity
docs ("quota consumed proportionally to token cost"). The cost model replaces them with
measured quota deltas as soon as three samples exist. Override with ``[routing.weights]``.
"""

from __future__ import annotations

from collections.abc import Mapping

#: Longest matching prefix wins, so specific ids go before families.
DEFAULT_WEIGHTS: Mapping[str, float] = {
    "gpt-6-luna": 0.05,
    "gpt-5.6-luna": 0.05,
    "gpt-6.1-terra": 0.5,
    "gpt-6.2-sol": 1.0,
    "gpt-6.1-sol": 1.0,
    "gpt-6-sol": 1.0,
    "gpt-6.3-astra": 1.3,
    "gpt-6.2-astra": 4.0,
    "gpt-6-astra": 4.0,
    "gemini-4-hydrogen": 0.3,
    #: Helium: Hydrogen's price (Google, 2026-12-18) and a claimed lower output-token use;
    #: no measured quota yet, so it starts at Hydrogen's prior.
    "gemini-helium": 0.3,
    "gemini-4-neon": 1.0,
    "gemini-4-carbon": 1.5,
    "gemini-pro-orchestrator": 1.2,
    "claude-sonnet": 0.5,
    "claude-opus": 1.0,
    "haiku": 0.05,
    "sonnet": 0.5,
    "opus": 1.0,
    #: Local Ollama models cost no quota, but small and slow: a low prior either way.
    "ollama/": 0.1,
}

EFFORT_FACTOR: Mapping[str, float] = {
    "low": 0.6,
    "medium": 1.0,
    "high": 1.6,
    "xhigh": 2.5,
    "max": 4.0,
    "ultra": 6.0,
    "persistent": 8.0,
}

#: Community A/B tests (not confirmed by Anthropic) found `claude -p` drains the 5-hour
#: window ~1.8x faster per token than the interactive client.
CLAUDE_HEADLESS_FACTOR = 1.8

_EFFORT_SUFFIXES = ("-low", "-medium", "-high", "-xhigh")


def model_weight(
    model: str | None, effort: str | None, overrides: Mapping[str, float] | None = None
) -> float:
    """Relative cost of one task on ``model`` at ``effort`` (1.0 when unknown)."""
    if not model:
        return 1.0
    table = {**DEFAULT_WEIGHTS, **(overrides or {})}
    key = model.lower()
    for suffix in _EFFORT_SUFFIXES:  # Antigravity slugs embed the effort
        if key.endswith(suffix):
            effort = effort or suffix[1:]
            key = key[: -len(suffix)]
            break
    matches = [prefix for prefix in table if key.startswith(prefix.lower())]
    base = table[max(matches, key=len)] if matches else 1.0
    return base * EFFORT_FACTOR.get(effort or "medium", 1.0)
