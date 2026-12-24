"""The provider contract shared by Claude Code, Codex and Antigravity."""

from __future__ import annotations

import json
import math
import re
import tempfile
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict

from orchestra.core import progress
from orchestra.core.config import PlanKind, ProviderSettings
from orchestra.core.env import build_child_env
from orchestra.core.errors import OrchestraError
from orchestra.core.models import ProviderName, QuotaSnapshot
from orchestra.core.process import ProcessResult, ProcessSpec, run_process
from orchestra.core.resolve import Executable, resolve_executable
from orchestra.schemas import extract_json
from orchestra.workspace import link_outside

#: git's own folder. Windows also finds it by its short name, and ignores a dot or a space at
#: the end of a name and what follows a colon.
GIT_NAMES = (".git", "GIT~*", ".git.*", ".git *", ".git:*")
Access = Literal["read-only", "workspace-write"]
ErrorKind = Literal["quota", "auth", "timeout", "invalid-output", "denied", "policy", "failed"]
HealthStatus = Literal["ok", "warn", "fail", "info"]

#: ``/`` is for OpenCode's ``provider/model`` ids; never first, so never an option or root.
_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$")
_QUOTA_TEXT = re.compile(
    r"usage limit|rate[ _-]?limit(?:ed| reached| exceeded)|RESOURCE_EXHAUSTED|"
    r"quota (?:reached|exceeded|exhausted)|individual quota|limit reached|\b429\b",
    re.IGNORECASE,
)
_AUTH_TEXT = re.compile(
    r"not logged in|not signed in|authentication (?:required|expired|timed out|failed)|"
    r"please (?:log ?in|sign ?in)|unauthori[sz]ed|\b401\b|invalid api key|login required",
    re.IGNORECASE,
)


class ProviderError(OrchestraError):
    """A provider refused or failed an operation; ``kind`` says why."""

    def __init__(self, kind: ErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ModelInfo(_Record):
    id: str
    family: str
    label: str
    efforts: tuple[str, ...] = ()
    default_effort: str | None = None
    pool: str


class AuthStatus(_Record):
    signed_in: bool
    #: True only for a consumer/business subscription login — never an API key.
    subscription: bool
    method: str
    detail: str = ""
    #: ``None`` when the CLI does not say (see :func:`plan_kind`, ADR 0011).
    plan: PlanKind | None = None
    #: The vendor's own plan name (``pro``, ``team``, ``free``…), for display only.
    plan_name: str = ""


#: Plan names that cost nothing. Any other reported name counts as paid: a wrong "paid"
#: only loses the free-first bonus, a wrong "free" would spend a subscription first.
_FREE_PLANS = frozenset({"free"})


def plan_kind(name: object) -> PlanKind | None:
    """Map a vendor plan name (Claude ``subscriptionType``, Codex ``planType``) to a kind."""
    if not isinstance(name, str) or not name.strip():
        return None
    return "free" if name.strip().lower() in _FREE_PLANS else "paid"


@dataclass(frozen=True, slots=True)
class TaskRequest:
    prompt: str
    cwd: Path
    model: str | None = None
    effort: str | None = None
    access: Access = "read-only"
    timeout_s: float | None = None
    idle_timeout_s: float | None = None
    #: Strict JSON Schema for the final answer, native or supplied in the prompt.
    json_schema: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class TaskResult:
    provider: ProviderName
    ok: bool
    text: str
    model: str | None
    error: ErrorKind | None = None
    error_message: str | None = None
    duration_s: float = 0.0
    usage: Mapping[str, int] = field(default_factory=dict)
    quota: tuple[QuotaSnapshot, ...] = ()
    warnings: tuple[str, ...] = ()
    #: The schema-shaped answer when ``TaskRequest.json_schema`` was set (still untrusted:
    #: validate with :func:`orchestra.schemas.parse_structured`).
    structured: Mapping[str, Any] | None = None


def classify_failure(text: str) -> ErrorKind:
    """Map an error message (never a whole successful transcript) to an error kind."""
    if _QUOTA_TEXT.search(text):
        return "quota"
    if _AUTH_TEXT.search(text):
        return "auth"
    return "failed"


def safe_token(value: str, what: str) -> str:
    """Model names and efforts end up in argv and in ``-c key="value"`` overrides."""
    if not _SAFE_TOKEN.fullmatch(value):
        raise ProviderError("policy", f"invalid {what}: {value!r}")
    return value


def iter_json_lines(text: str) -> Iterator[dict[str, Any]]:
    """Yield JSON objects from JSONL output, skipping banners and partial lines."""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        try:
            value = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            yield value


def as_dict(value: object) -> dict[str, Any]:
    """``value`` if it is a JSON object, else an empty one (CLI output is untrusted)."""
    return value if isinstance(value, dict) else {}


def as_str(value: object) -> str:
    return value if isinstance(value, str) else ""


def epoch_to_datetime(value: object) -> datetime | None:
    if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
        try:
            seconds = value / 1000 if value >= 100_000_000_000 else value
            return datetime.fromtimestamp(seconds, UTC)
        except (ValueError, OSError, OverflowError):
            return None
    return None


def clamp_fraction(value: object) -> float | None:
    if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value):
        return min(1.0, max(0.0, float(value)))
    return None


class Provider(ABC):
    """One official agent CLI. Subclasses only build argv and parse output."""

    name: ClassVar[ProviderName]
    binary: ClassVar[str]
    label: ClassVar[str]
    #: Whether quota can be read without spending any (a zero-token command).
    direct_quota: ClassVar[bool]
    quota_pools: ClassVar[tuple[str, ...]] = ()
    workspace_write: ClassVar[bool] = False
    #: The CLI limits writing by its own rules, not by a sandbox of the system: ``doctor
    #: --deep`` tries it, and a repository with links that lead out of it is refused.
    write_canary: ClassVar[bool] = False
    native_schema: ClassVar[bool] = True

    #: Cheapest model/effort for probes such as the read-only canary.
    probe_model: ClassVar[str]
    probe_effort: ClassVar[str | None] = None
    #: A person answering by hand: no binary, no quota, never routed automatically.
    human: ClassVar[bool] = False
    #: Company behind the models: a critic must come from a different one than the author.
    vendor: ClassVar[str]
    #: Other names accepted in role specs (``claude`` → ``claude-code``).
    aliases: ClassVar[tuple[str, ...]] = ()
    #: Model and effort used when a request or a role names only the provider.
    default_model: ClassVar[str | None] = None
    default_effort: ClassVar[str | None] = None
    #: What the user must keep switched off so the account cannot bill overflow (ADR 0002).
    overage_hint: ClassVar[str | None] = None
    #: How to install the CLI and sign in with the user's own subscription or free plan
    #: (ADR 0011); ``orchestra setup`` prints them, it never runs them.
    install_hint: ClassVar[str | None] = None
    login_hint: ClassVar[str | None] = None

    @property
    def reads_quota(self) -> bool:
        return self.direct_quota

    @classmethod
    def can_write(cls, model: str | None, settings: ProviderSettings) -> bool:
        """Static routing check. The CLI's runtime policy still applies."""
        name = (model or cls.default_model or "").lower()
        return cls.workspace_write and not any(m.lower() in name for m in settings.blocked_models)

    @classmethod
    def is_free_model(cls, model: str | None) -> bool:  # noqa: ARG003 - overrides use it
        """A model that costs nothing whatever the plan (free tier, local); for history."""
        return False

    @classmethod
    def pool_of_model(cls, model: str | None) -> str:  # noqa: ARG003 - overrides use it
        """The quota pool a model draws from; one pool per provider unless overridden."""
        return cls.name

    def __init__(self, settings: ProviderSettings, *, environ: Mapping[str, str] | None = None):
        self.settings = settings
        self._environ = environ
        self._executable: Executable | None = None

    # ------------------------------------------------------------ plumbing
    def executable(self) -> Executable:
        if self._executable is None:
            self._executable = resolve_executable(
                self.binary, override=self.settings.executable, environ=self._environ
            )
        return self._executable

    def extra_env(self) -> dict[str, str]:
        return {}

    def child_env(self) -> dict[str, str]:
        return build_child_env(self._environ, extra=self.extra_env())

    def run_env(self, request: TaskRequest) -> dict[str, str]:
        """Environment of one task run; providers override it to tie config to the model."""
        return self.child_env()

    async def call(
        self,
        args: Sequence[str],
        *,
        stdin: bytes | None = None,
        cwd: Path | None = None,
        timeout_s: float = 60.0,
        idle_timeout_s: float | None = None,
        env: dict[str, str] | None = None,
        on_stdout_line: Callable[[bytes], None] | None = None,
    ) -> ProcessResult:
        spec = ProcessSpec(
            argv=self.executable().argv(*args),
            env=self.child_env() if env is None else env,
            stdin=stdin,
            cwd=cwd,
            timeout_s=timeout_s,
            idle_timeout_s=idle_timeout_s,
            on_stdout_line=on_stdout_line,
        )
        return await run_process(spec)

    def check_policy(self, request: TaskRequest) -> None:
        if request.access != "read-only" and not self.workspace_write:
            raise ProviderError("policy", f"{self.label} cannot edit a workspace")
        model = request.model if request.model is not None else self.default_model
        if model is not None:
            safe_token(model, "model")
            lowered = model.lower()
            for blocked in self.settings.blocked_models:
                if blocked.lower() in lowered:
                    raise ProviderError(
                        "policy",
                        f"{self.label}: model {model!r} is blocked "
                        f"(outside the subscription; see ADR 0002)",
                    )
        if request.effort is not None:
            safe_token(request.effort, "effort")

    def is_blocked(self, model_id: str) -> bool:
        lowered = model_id.lower()
        return any(blocked.lower() in lowered for blocked in self.settings.blocked_models)

    def billing_warnings(self) -> list[str]:
        """Accounts whose billing the user must keep off; ``doctor`` shows each one."""
        return []

    def progress_text(self, event: Mapping[str, Any], cwd: Path) -> str | None:
        """A short step (``Read app.py``) for one JSONL event of a run, else ``None``."""
        return None

    def _progress_listener(
        self, request: TaskRequest
    ) -> tuple[progress.ProgressFn | None, Callable[[bytes], None] | None]:
        report = progress.current()
        if report is None:
            return None, None

        def on_line(line: bytes) -> None:
            stripped = line.strip()
            if not stripped.startswith(b"{"):
                return
            try:
                event = json.loads(stripped)
            except ValueError:
                return
            if isinstance(event, dict) and (text := self.progress_text(event, request.cwd)):
                report(self.name, text)

        return report, on_line

    async def health(self) -> list[tuple[str, HealthStatus, str]]:
        """Extra ``doctor`` rows (name, status, detail) beyond the common checks."""
        return []

    # ----------------------------------------------------------- operations
    async def version(self) -> str:
        result = await self.call(["--version"], timeout_s=60)
        if not result.ok:
            raise ProviderError("failed", f"{self.label}: --version failed: {result.stderr_text}")
        return result.stdout_text.strip().splitlines()[0] if result.stdout_text.strip() else ""

    async def _refuse_links(self, request: TaskRequest) -> None:
        if request.access == "read-only" or not self.write_canary:
            return
        if link := await link_outside(request.cwd):
            raise ProviderError(
                "denied",  # another agent can do it
                f"{self.label}: the link {link} leads out of the project, and only its own rules "
                "keep this agent inside; use another agent to edit here",
            )

    async def run(self, request: TaskRequest) -> TaskResult:
        try:
            self.check_policy(request)
            await self._refuse_links(request)
        except ProviderError as exc:
            return TaskResult(
                provider=self.name,
                ok=False,
                text="",
                model=request.model,
                error=exc.kind,
                error_message=str(exc),
            )
        report, on_line = self._progress_listener(request)
        if report is not None:
            model = request.model or self.default_model
            report(self.name, f"started{f' ({model})' if model else ''}")
        with tempfile.TemporaryDirectory(prefix="orchestra-run-") as scratch:
            args, stdin = self.build_run(request, Path(scratch))
            result = await self.call(
                args,
                stdin=stdin,
                cwd=request.cwd,
                timeout_s=request.timeout_s or self.settings.timeout_s,
                idle_timeout_s=request.idle_timeout_s or self.settings.idle_timeout_s,
                env=self.run_env(request),
                on_stdout_line=on_line,
            )
        parsed = self.parse_run(result, request)
        if parsed.ok and request.json_schema is not None and not self.native_schema:
            parsed = replace(parsed, structured=extract_json(parsed.text))
        if parsed.ok and request.json_schema is not None and parsed.structured is None:
            parsed = replace(
                parsed,
                ok=False,
                error="invalid-output",
                error_message=f"{self.label} returned no structured answer for the schema",
            )
        if report is not None:
            outcome = "done" if parsed.ok else f"failed ({parsed.error or 'error'})"
            report(self.name, f"{outcome} in {result.duration_s:.0f}s")
        return parsed

    def timeout_result(self, result: ProcessResult, request: TaskRequest) -> TaskResult:
        reason = "no output" if result.idle_timed_out else "time limit"
        return TaskResult(
            provider=self.name,
            ok=False,
            text="",
            model=request.model,
            error="timeout",
            error_message=f"{self.label} killed after {result.duration_s:.0f}s ({reason})",
            duration_s=result.duration_s,
        )

    @abstractmethod
    async def auth_status(self) -> AuthStatus: ...

    async def plan(self) -> PlanKind | None:
        """The configured plan, else the detected one; ``None`` when unknown."""
        if self.settings.plan is not None:
            return self.settings.plan
        try:
            return (await self.auth_status()).plan
        except Exception:
            return None

    @abstractmethod
    async def catalog(self) -> list[ModelInfo]: ...

    @abstractmethod
    async def quota(self) -> list[QuotaSnapshot]:
        """Current quota without spending any; ``[]`` when the CLI has no such command."""

    async def quota_report(self) -> tuple[list[QuotaSnapshot], list[str]]:
        """Quota plus warnings about paid overflow the account would allow."""
        return await self.quota(), []

    @abstractmethod
    def build_run(self, request: TaskRequest, scratch: Path) -> tuple[list[str], bytes]:
        """argv and stdin for a run; ``scratch`` is a private temp dir for side files."""

    @abstractmethod
    def parse_run(self, result: ProcessResult, request: TaskRequest) -> TaskResult: ...
