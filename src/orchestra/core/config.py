"""Layered TOML configuration, validated with pydantic.

Layers, later wins (tables are merged key by key):

1. built-in defaults (the model defaults below);
2. user file ``<config_dir>/config.toml``;
3. a profile (``--profile`` or ``profile = "…"``): built-in or ``[profiles.<name>]`` in the
   user file;
4. project file ``<cwd>/.orchestra.toml``;
5. command-line flags.

A project file comes with whatever repository the user happens to be in, so it is
untrusted: it may tune behaviour (timeouts, enabled providers) but must not choose which
programs ai-orchestra launches or where it writes. Such keys are accepted only from the
user file; in a project file they are an error, never silently honoured.
"""

from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from orchestra.core import paths
from orchestra.core.errors import ConfigError

USER_FILE_NAME = "config.toml"
PROJECT_FILE_NAME = ".orchestra.toml"
#: Keys a repository must not control: which programs run and which paid models unlock.
_USER_ONLY_PROVIDER_KEYS = (
    "executable",
    "blocked_models",
    "allowed_models",
    "plan",
    "budget",
    "allow_paid",
    "usage_file",
    "max_ai_credits",
)
#: Routing keys that decide how much of the user's own quota is spent: user file only.
_USER_ONLY_ROUTING_KEYS = ("claude_reserve", "codex_reserve", "block_at")
#: Providers outside the default tiers: only the user decides to send code there.
_OPT_IN = ("copilot", "opencode")
_SWITCH = TypeAdapter(bool)
_ROLE_SPEC = re.compile(r"^(auto|[a-z][a-z-]*(:[A-Za-z0-9][A-Za-z0-9._:/-]*)?(@[A-Za-z0-9._-]+)?)$")

Strategy = Literal["balanced", "quality", "economy", "speed", "burn", "free-first"]
#: Where a login's quota comes from (ADR 0011): a free plan, a paid subscription, a model
#: on this machine, or an API key kept inside the CLI's own store.
PlanKind = Literal["free", "paid", "local", "key"]
Tier = Literal["quick", "standard", "deep"]
ROLE_NAMES = ("planner", "worker", "critic", "scout", "synthesizer")


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProviderSettings(_Section):
    enabled: bool = True
    #: Absolute path to the CLI plus optional leading arguments; ``None`` = auto-resolve.
    executable: tuple[str, ...] | None = None
    timeout_s: float = Field(default=900.0, gt=0)
    idle_timeout_s: float | None = Field(default=300.0, gt=0)
    #: Model ids (case-insensitive substrings) that are never run — e.g. models billed
    #: outside the subscription (ADR 0002).
    blocked_models: tuple[str, ...] = ()
    #: Exact model ids a multi-provider CLI (OpenCode) may run beyond its free default set;
    #: user file only, so a repository cannot point a role at a paid key.
    allowed_models: tuple[str, ...] = ()
    #: The account's plan when the CLI cannot report it (Antigravity); wins over detection.
    plan: PlanKind | None = None
    #: Share of every quota window the orchestrator may use (a small free pool can be
    #: kept mostly for the user's own work); beyond it the pool is blocked, never topped up.
    budget: float | None = Field(default=None, gt=0.0, le=1.0)
    #: May this CLI spend money beyond the plan (Claude extra usage, Codex credits, Google
    #: AI credits, Copilot additional paid usage)? Off: a pool whose account can overflow
    #: into paid credits is blocked, and an exhausted pool waits for its reset. On: an
    #: exhausted pool stays usable and the CLI's own paid overflow takes over (ADR 0002).
    allow_paid: bool = False
    #: Copilot only: ``--max-ai-credits`` for every task, a hard ceiling per task that
    #: counts all AI credits (the plan's included ones too). ``None``: no ceiling.
    max_ai_credits: float | None = Field(default=None, gt=0.0)


class ClaudeCodeSettings(ProviderSettings):
    usage_file: Path | None = None
    #: Fable is not included in Claude Pro: it bills usage credits from the first request.
    #: The default lives on the type so a partial user table keeps it.
    blocked_models: tuple[str, ...] = ("fable",)


class ManualSettings(ProviderSettings):
    """The human relay (web chats) is opt-in and waits for a person, not a program."""

    enabled: bool = False
    timeout_s: float = Field(default=1800.0, gt=0)
    idle_timeout_s: float | None = None


class Providers(_Section):
    """One table per provider. Providers registered later (``providers/registry.py``) need
    no field here: any other ``[providers.<name>]`` table is validated as
    :class:`ProviderSettings`, and a name no provider claims is an error when providers
    are built."""

    model_config = ConfigDict(extra="allow", frozen=True)
    __pydantic_extra__: dict[str, ProviderSettings] = Field(init=False)

    claude_code: ClaudeCodeSettings = ClaudeCodeSettings()
    codex: ProviderSettings = ProviderSettings()
    #: agy prints its answer only when it is done: a long one means minutes of silence,
    #: which the default idle limit took for a hang (audit C13).
    antigravity: ProviderSettings = ProviderSettings(idle_timeout_s=1200.0)
    manual: ManualSettings = ManualSettings()

    @model_validator(mode="after")
    def _extra_names(self) -> Providers:
        for name in self.model_extra or {}:
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", name):
                raise ValueError(f"invalid provider section name {name!r}")
        return self

    def section(self, name: str) -> ProviderSettings | None:
        """The settings table ``[providers.<name>]`` (``name`` uses ``_``), if any."""
        if name in type(self).model_fields:
            value = getattr(self, name)
            return value if isinstance(value, ProviderSettings) else None
        return (self.model_extra or {}).get(name)


def _check_role_specs(values: tuple[str, ...]) -> tuple[str, ...]:
    for value in values:
        if not _ROLE_SPEC.fullmatch(value.strip()):
            raise ValueError(f"invalid role spec {value!r}; use provider[:model][@effort]")
    return values


def _no_manual(values: tuple[str, ...]) -> tuple[str, ...]:
    """Tiers and roles feed the automatic router, which must never block on a person; a
    project file could otherwise park a run on the relay (ADR 0008)."""
    for value in values:
        if value.strip().partition(":")[0].partition("@")[0] == "manual":
            raise ValueError(
                "the manual relay cannot be set in config; name it on the command line "
                "(e.g. --members codex,manual)"
            )
    return values


class Tiers(_Section):
    """Candidates per difficulty tier, in order of preference (router may reorder)."""

    quick: tuple[str, ...] = (
        "codex:gpt-6-luna@high",
        "antigravity:gemini-4-hydrogen-medium",
        "claude-code:haiku@low",
    )
    standard: tuple[str, ...] = (
        "codex:gpt-6.2-sol@medium",
        "antigravity:gemini-4-neon-medium",
        "claude-code:sonnet@medium",
    )
    deep: tuple[str, ...] = (
        "codex:gpt-6.3-astra@medium",
        "antigravity:gemini-4-neon-high",
        "claude-code:opus@medium",
    )

    @field_validator("quick", "standard", "deep")
    @classmethod
    def _valid(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return _no_manual(_check_role_specs(values))


class Roles(_Section):
    """``auto`` lets the router choose; otherwise ``provider[:model][@effort]``."""

    planner: str = "auto"
    worker: str = "auto"
    critic: str = "auto"
    scout: str = "auto"
    synthesizer: str = "auto"

    @field_validator("planner", "worker", "critic", "scout", "synthesizer")
    @classmethod
    def _valid(cls, value: str) -> str:
        return _no_manual(_check_role_specs((value,)))[0]


class RoleTiers(_Section):
    planner: Tier = "deep"
    worker: Tier = "standard"
    critic: Tier = "standard"
    scout: Tier = "quick"
    synthesizer: Tier = "standard"


class Routing(_Section):
    strategy: Strategy = "balanced"
    #: Share of Claude's 5-hour window kept for the user's own work; Claude is not used as
    #: a worker/scout/member beyond 1 - reserve (the conductor session shares this pool).
    claude_reserve: float = Field(default=0.40, ge=0.0, le=1.0)
    #: The same for Codex: its quota is shared with the user's ChatGPT (audit G1).
    codex_reserve: float = Field(default=0.40, ge=0.0, le=1.0)
    #: A pool is *blocked* at this used fraction of any window, *save* from ``save_at``.
    block_at: float = Field(default=0.95, gt=0.0, le=1.0)
    save_at: float = Field(default=0.75, gt=0.0, le=1.0)
    #: *burn*: the weekly window resets within this many hours with quota left over.
    burn_hours: float = Field(default=36.0, ge=0.0)
    #: Measure quota spent per run (zero-cost reads before/after) to learn real costs.
    measure_cost: bool = True
    #: Relative cost overrides per model id (see ``routing.weights.DEFAULT_WEIGHTS``).
    weights: dict[str, float] = Field(default_factory=dict)
    tiers: Tiers = Tiers()
    role_tiers: RoleTiers = RoleTiers()


STEP_KINDS = (
    "plan",  # planner writes a structured plan (read-only)
    "baseline",  # verification must already pass before any change (refactor)
    "repro",  # worker adds a failing test that reproduces the problem
    "expect-fail",  # verification must FAIL now (proves the reproduction)
    "implement",  # worker changes code in the run's worktree
    "tests",  # worker adds or extends tests
    "docs",  # worker writes documentation
    "verify",  # controller runs the verification commands
    "review",  # blind critic from another vendor; findings feed the fix loop
    "research",  # read-only answer with file references; no worktree changes
)


#: Steps that edit files or run code; they only ever happen inside an isolated worktree.
WRITE_STEPS = ("baseline", "repro", "expect-fail", "implement", "tests", "docs", "verify")


class ModeSpec(_Section):
    """A workflow as data: ordered step kinds plus extra instructions for the agents."""

    steps: tuple[str, ...]
    instructions: str = ""
    writes: bool = True

    @model_validator(mode="after")
    def _read_only_modes_cannot_write(self) -> ModeSpec:
        writing = sorted(set(self.steps) & set(WRITE_STEPS))
        if not self.writes and writing:
            raise ValueError(f"a read-only mode (writes = false) cannot contain {writing}")
        return self

    @field_validator("steps")
    @classmethod
    def _known_steps(cls, steps: tuple[str, ...]) -> tuple[str, ...]:
        unknown = [step for step in steps if step not in STEP_KINDS]
        if unknown:
            raise ValueError(f"unknown step kinds {unknown}; known: {list(STEP_KINDS)}")
        if not steps:
            raise ValueError("a mode needs at least one step")
        return steps


class Verify(_Section):
    #: Commands as argv lists, e.g. [["python", "-m", "pytest", "-q"]]; empty = autodetect.
    #: User file or flags only: a repository must not choose what ai-orchestra executes.
    commands: tuple[tuple[str, ...], ...] = ()
    timeout_s: float = Field(default=900.0, gt=0)
    max_fixes: int = Field(default=2, ge=0, le=5)
    #: A worker still failing after ``max_fixes`` rounds hands the task, once, to a worker
    #: of another vendor (from the tier lists, never outside the plan) with its own rounds.
    handoff: bool = True
    critic: Literal["always", "on-failure", "never"] = "always"
    fail_on: Literal["critical", "high", "medium", "low", "info"] = "high"


def _inside(value: str) -> str:
    """A path in the project with ``/``; ``.`` and an empty one are its root."""
    path = PurePosixPath(value.replace("\\", "/"))
    if path.is_absolute() or PureWindowsPath(value).drive or ".." in path.parts:
        raise ValueError(f"{value!r} is not a path inside the project")
    return "" if path == PurePosixPath(".") else str(path)


_Inside = Annotated[str, AfterValidator(_inside)]


class ProjectCommand(_Section):
    """``["npm", "test"]``, or ``{ run = ["npm", "test"], cwd = "web" }`` for a folder."""

    run: tuple[str, ...] = Field(min_length=1)
    cwd: _Inside = ""

    @model_validator(mode="before")
    @classmethod
    def _plain_list(cls, value: Any) -> Any:
        return {"run": value} if isinstance(value, list | tuple) else value


class Project(_Section):
    """What one repository needs besides its files in git: ``[projects."E:/work/shop"]``.

    Only the user file has these tables: they say what runs on this machine."""

    #: The checks, in place of the ones found by their files at the root.
    commands: tuple[ProjectCommand, ...] = ()
    #: Run in every new worktree before the checks, e.g. ``npm ci``.
    setup: tuple[ProjectCommand, ...] = ()
    #: Files or folders that git does not record, copied from the user's checkout
    #: (``.env``). The agents can read them; they are never committed.
    files: tuple[_Inside, ...] = Field(default=(), alias="copy")
    #: Files that belong to the checks although only an npm script or a Makefile names them:
    #: names, patterns or folders. An edit of one is tried against the original.
    protect: tuple[_Inside, ...] = ()


class Settings(_Section):
    providers: Providers = Providers()
    state_dir: Path | None = None
    max_output_mb: int = Field(default=32, ge=1, le=512)
    roles: Roles = Roles()
    routing: Routing = Routing()
    #: Profile applied by default; ``--profile`` overrides it.
    profile: str | None = None
    #: User-defined profiles: partial settings tables (only from the user file).
    profiles: dict[str, dict[str, Any]] = Field(default_factory=dict)
    verify: Verify = Verify()
    #: Custom workflows on top of the built-in ones (``orchestra modes``).
    modes: dict[str, ModeSpec] = Field(default_factory=dict)
    #: By the root folder of the repository (only from the user file).
    projects: dict[str, Project] = Field(default_factory=dict)

    @field_validator("projects")
    @classmethod
    def _absolute(cls, projects: dict[str, Project]) -> dict[str, Project]:
        for key in projects:
            if not Path(key).expanduser().is_absolute():
                raise ValueError(f"[projects] needs the full path of a repository, not {key!r}")
        return projects

    def project(self, root: Path) -> Project:
        """The user's table for the repository at ``root``; empty if there is none."""
        wanted = _same_folder(root)
        for key, project in self.projects.items():
            if _same_folder(Path(key).expanduser()) == wanted:
                return project
        return Project()

    def resolved_state_dir(self) -> Path:
        return self.state_dir if self.state_dir is not None else paths.state_dir()


def _same_folder(path: Path) -> str:
    return os.path.normcase(os.path.realpath(path))


def deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    """Merge ``override`` into ``base``; nested tables merge, everything else replaces."""
    merged = dict(base)
    for key, value in override.items():
        current = merged.get(key)
        if isinstance(current, Mapping) and isinstance(value, Mapping):
            merged[key] = deep_merge(current, value)
        else:
            merged[key] = value
    return merged


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc


BUILTIN_PROFILES: dict[str, dict[str, Any]] = {
    "cheap": {"routing": {"strategy": "economy"}},
    "fast": {"routing": {"strategy": "speed"}},
    "max-quality": {
        "routing": {"strategy": "quality", "role_tiers": {"worker": "deep", "critic": "deep"}}
    },
    "night-burn": {"routing": {"strategy": "burn", "claude_reserve": 0.10}},
    # Without Claude and ChatGPT: Gemini writes, Copilot or a free Zen model reviews. A profile
    # and not the default, because the code then goes to two more companies.
    "free": {
        "providers": {"claude_code": {"enabled": False}, "codex": {"enabled": False}},
        "routing": {
            "tiers": {
                "quick": [
                    "antigravity:gemini-4-hydrogen-medium",
                    "copilot:auto",
                    "opencode:opencode/deepseek-v4.1-flash-free",
                ],
                "standard": [
                    "antigravity:gemini-4-neon-medium",
                    "copilot:auto",
                    "opencode:opencode/deepseek-v4.1-flash-free",
                ],
                "deep": [
                    "antigravity:gemini-4-neon-high",
                    "copilot:auto",
                    "opencode:opencode/deepseek-v4.1-flash-free",
                ],
            }
        },
    },
}


def user_only_keys(layer: Mapping[str, Any]) -> list[str]:
    """Security-sensitive keys present in ``layer`` that only the user file may set."""
    # "profile" too: a repository must not pick one of the user's trusted profiles.
    # profile/profiles: a repository must not pick or define trusted profiles; modes and
    # verify: it must not redefine workflows (e.g. turn off isolation or the critic) or
    # choose what gets executed.
    # projects: which commands run and which files outside git the agents may read.
    keys = ("state_dir", "profiles", "profile", "modes", "verify", "projects")
    found = [key for key in keys if key in layer]
    routing = layer.get("routing")
    if isinstance(routing, Mapping):
        found += [f"routing.{key}" for key in _USER_ONLY_ROUTING_KEYS if key in routing]
    providers = layer.get("providers")
    if isinstance(providers, Mapping):
        # Turning on the human relay makes runs wait for a person: the user decides that.
        if "manual" in providers:
            found.append("providers.manual")
        found += [
            f"providers.{name}.{key}"
            for name, section in providers.items()
            if isinstance(section, Mapping)
            for key in _USER_ONLY_PROVIDER_KEYS
            if key in section
        ]
    return found


def sends_elsewhere(user: Mapping[str, Any], project: Mapping[str, Any]) -> list[str]:
    """What a project file asks for that would send code to a company the user did not choose:
    a provider the user switched off, or one outside the default tiers."""

    def names(layer: Mapping[str, Any]) -> set[str]:
        routing, roles = layer.get("routing"), layer.get("roles")
        tiers = routing.get("tiers") if isinstance(routing, Mapping) else None
        specs = list(roles.values()) if isinstance(roles, Mapping) else []
        for tier in tiers.values() if isinstance(tiers, Mapping) else ():
            specs += tier if isinstance(tier, list) else []
        found = {re.split("[:@]", spec.strip())[0] for spec in specs if isinstance(spec, str)}
        return {"copilot" if name == "github-copilot" else name for name in found}

    def switched(layer: Mapping[str, Any], *, on: bool) -> set[str]:
        """Providers whose ``enabled`` is ``on``, read as the settings read it (``"yes"``, 1)."""
        providers = layer.get("providers")
        tables = providers.items() if isinstance(providers, Mapping) else ()
        found = set()
        for name, table in tables:
            if isinstance(table, Mapping) and "enabled" in table:
                try:
                    if _SWITCH.validate_python(table["enabled"]) is on:
                        found.add(name)
                except ValidationError:
                    continue  # the settings refuse it with a message of their own
        return found

    off = switched(user, on=False)
    chosen = names(user) | switched(user, on=True)
    found = [f"providers.{name}.enabled" for name in sorted(switched(project, on=True) & off)]
    return found + sorted((names(project) & set(_OPT_IN)) - (chosen - off))


def config_files(*, cwd: Path | None = None, config_dir: Path | None = None) -> list[Path]:
    """The candidate files in the order they are applied."""
    user = (config_dir if config_dir is not None else paths.config_dir()) / USER_FILE_NAME
    project = (cwd if cwd is not None else Path.cwd()) / PROJECT_FILE_NAME
    return [user, project]


@dataclass(frozen=True, slots=True)
class LoadedConfig:
    settings: Settings
    #: Dotted key → where its value came from: default, user, profile:<name>, project, flag.
    sources: dict[str, str]
    profile: str | None
    files: tuple[Path, ...]


def flatten(data: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for key, value in data.items():
        dotted = f"{prefix}{key}"
        if isinstance(value, Mapping) and value and key not in ("weights", "profiles", "projects"):
            flat.update(flatten(value, f"{dotted}."))
        else:
            flat[dotted] = value
    return flat


def _profile_layer(name: str, user_profiles: Mapping[str, Any]) -> dict[str, Any]:
    if name in user_profiles:
        layer = user_profiles[name]
    elif name in BUILTIN_PROFILES:
        layer = BUILTIN_PROFILES[name]
    else:
        known = sorted({*BUILTIN_PROFILES, *user_profiles})
        raise ConfigError(f"unknown profile {name!r}; available: {', '.join(known)}")
    if not isinstance(layer, Mapping):
        raise ConfigError(f"profile {name!r} must be a table")
    if "profiles" in layer or "profile" in layer:
        raise ConfigError(f"profile {name!r} cannot define or select profiles")
    return dict(layer)


def load_config(
    *,
    cwd: Path | None = None,
    config_dir: Path | None = None,
    profile: str | None = None,
    overrides: Mapping[str, Any] | None = None,
) -> LoadedConfig:
    """Merge all layers, validate, and remember where every value came from."""
    user_file, project_file = config_files(cwd=cwd, config_dir=config_dir)
    user = _read_toml(user_file)
    project = _read_toml(project_file)
    if forbidden := user_only_keys(project):
        raise ConfigError(
            f"{project_file}: {', '.join(forbidden)} may only be set in the user config "
            f"({user_file}); a repository must not choose which programs ai-orchestra "
            "runs, which paid models unlock or where it writes"
        )
    chosen = profile or user.get("profile")
    layers: list[tuple[str, dict[str, Any]]] = [("user", user)]
    if chosen:
        raw_profiles = user.get("profiles")
        user_profiles: Mapping[str, Any] = raw_profiles if isinstance(raw_profiles, Mapping) else {}
        layers.append((f"profile:{chosen}", _profile_layer(str(chosen), user_profiles)))
    own: dict[str, Any] = {}
    for _label, layer in layers:
        own = deep_merge(own, layer)
    if elsewhere := sends_elsewhere(own, project):
        raise ConfigError(
            f"{project_file}: {', '.join(elsewhere)}: only you can choose to send your code there; "
            f"name it in your user config ({user_file}), e.g. [providers.copilot] enabled = true"
        )
    layers += [("project", project), ("flag", dict(overrides or {}))]

    merged: dict[str, Any] = {}
    sources = dict.fromkeys(flatten(Settings().model_dump(mode="python")), "default")
    for label, layer in layers:
        if not layer:
            continue
        merged = deep_merge(merged, layer)
        sources.update(dict.fromkeys(flatten(layer), label))
    if (overrides or {}).get("verify", {}).get("commands"):  # `--verify` is about this run
        merged["projects"] = {
            key: {name: value for name, value in project.items() if name != "commands"}
            for key, project in merged.get("projects", {}).items()
        }
    try:
        settings = Settings.model_validate(merged)
    except ValidationError as exc:
        names = {"user": str(user_file), "project": str(project_file)}
        where = ", ".join(names.get(label, label) for label, layer in layers if layer) or "defaults"
        raise ConfigError(f"invalid configuration ({where}):\n{exc}") from exc
    files = tuple(path for path, layer in ((user_file, user), (project_file, project)) if layer)
    return LoadedConfig(settings, sources, str(chosen) if chosen else None, files)


def load_settings(*, cwd: Path | None = None, config_dir: Path | None = None) -> Settings:
    return load_config(cwd=cwd, config_dir=config_dir).settings
