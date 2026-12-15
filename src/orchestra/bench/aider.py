"""Aider Polyglot benchmark, Python track (34 Exercism exercises, MIT).

The exercises are downloaded on first use into the state folder, pinned to one commit,
and never vendored. The agent gets the instructions and the stub; the exercise's test
file is the hidden test; ``.meta/example.py`` is the reference solution for
``--self-check``. Unlike Aider's own harness, the tests stay hidden and there is no
second attempt with the test output: every arm gets the same single shot.
"""

from __future__ import annotations

from pathlib import Path

from orchestra.bench.tasks import BenchTask
from orchestra.core.errors import OrchestraError
from orchestra.workspace import git

REPO_URL = "https://github.com/Aider-AI/polyglot-benchmark.git"
#: main as of 2024-12-22; bump deliberately, results are only comparable per commit.
PINNED_COMMIT = "7e0611e77b54e2dea774cdc0aa00cf9f7ed6144f"
PRACTICE = "python/exercises/practice"
PYPROJECT = b'[project]\nname = "exercise"\nversion = "0"\n\n[tool.pytest.ini_options]\n'


async def _git_ok(cwd: Path, *args: str, timeout_s: float = 600.0) -> str:
    result = await git(cwd, *args, timeout_s=timeout_s)
    if not result.ok:
        raise OrchestraError(f"git {' '.join(args)} failed: {result.stderr_text.strip()}")
    return result.stdout_text.strip()


async def ensure_checkout(cache: Path) -> Path:
    """The pinned exercises folder, cloning (sparse, blob-less) on first use."""
    if (cache / ".git").is_dir():
        head = await _git_ok(cache, "rev-parse", "HEAD")
        if head == PINNED_COMMIT:
            return cache / PRACTICE
        await _git_ok(cache, "fetch", "--quiet", "--filter=blob:none", "origin", PINNED_COMMIT)
    else:
        cache.parent.mkdir(parents=True, exist_ok=True)
        await _git_ok(
            cache.parent,
            "clone",
            "--quiet",
            "--filter=blob:none",
            "--no-checkout",
            REPO_URL,
            str(cache),
        )
        await _git_ok(cache, "sparse-checkout", "set", PRACTICE)
    await _git_ok(cache, "checkout", "--quiet", "--detach", PINNED_COMMIT)
    return cache / PRACTICE


def _instructions(exercise: Path) -> str:
    docs = exercise / ".docs"
    parts = [
        (docs / name).read_text(encoding="utf-8").strip()
        for name in ("instructions.md", "instructions.append.md")
        if (docs / name).is_file()
    ]
    return "\n\n".join(parts)


def load_aider(practice: Path) -> list[BenchTask]:
    tasks = []
    for exercise in sorted(path for path in practice.iterdir() if path.is_dir()):
        module = exercise.name.replace("-", "_")
        stub = exercise / f"{module}.py"
        test = exercise / f"{module}_test.py"
        example = exercise / ".meta" / "example.py"
        if not (stub.is_file() and test.is_file()):
            continue
        prompt = (
            f"{_instructions(exercise)}\n\n"
            f"Implement this in `{module}.py`. Keep the names of the existing functions and "
            "classes, use only the Python standard library, and do not rename the file."
        )
        tasks.append(
            BenchTask(
                id=f"aider/{exercise.name}",
                source="aider",
                title=exercise.name,
                mode="auto",
                prompt=prompt,
                files={f"{module}.py": stub.read_bytes(), "pyproject.toml": PYPROJECT},
                # Other top-level files are test helpers (paasio's test_utils.py).
                hidden={
                    path.name: path.read_bytes()
                    for path in sorted(exercise.iterdir())
                    if path.is_file() and path != stub
                },
                solution={f"{module}.py": example.read_bytes()} if example.is_file() else None,
            )
        )
    if not tasks:
        raise OrchestraError(f"no exercises found in {practice}")
    return tasks
