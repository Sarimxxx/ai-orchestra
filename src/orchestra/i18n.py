"""Russian and English for the CLI's own words (``--lang``, ``ORCHESTRA_LANG``, system).

Only what ai-orchestra itself prints to a person is translated: error prefixes, hints,
progress lines. ``--json`` output, agent answers and messages raised deep in the code stay
as they are, and the library default is English, so tests and embedders see one language.
"""

from __future__ import annotations

import contextlib
import locale
import os
import string
import sys
from collections.abc import Generator, Mapping
from contextvars import ContextVar
from typing import Literal

Lang = Literal["en", "ru"]
LANGS: tuple[Lang, ...] = ("en", "ru")
LANG_VAR = "ORCHESTRA_LANG"

#: Windows primary language ids: LANG_RUSSIAN, LANG_ENGLISH.
_WINDOWS_PRIMARY: dict[int, Lang] = {0x19: "ru", 0x09: "en"}

_current: ContextVar[Lang] = ContextVar("orchestra_lang", default="en")

#: key → text per language; ``{name}`` fields are filled by :func:`t`.
MESSAGES: dict[str, dict[Lang, str]] = {
    "error": {"en": "orchestra: error: {message}", "ru": "orchestra: ошибка: {message}"},
    "hint": {"en": "  what to do: {text}", "ru": "  что сделать: {text}"},
    "warning": {"en": "warning: {text}", "ru": "предупреждение: {text}"},
    "routing": {
        "en": "checking quotas and picking agents...",
        "ru": "проверяю лимиты и выбираю агентов...",
    },
    "routed": {
        "en": "routed: {tried} ({tier}, {strategy})",
        "ru": "маршрут: {tried} ({tier}, {strategy})",
    },
    "agent_failed": {
        "en": "orchestra: {provider} failed ({kind}): {message}",
        "ru": "orchestra: {provider} не справился ({kind}): {message}",
    },
    "member_failed": {"en": "  failed: {kind}: {message}", "ru": "  сбой: {kind}: {message}"},
    "yes_no": {"en": "{question} [y/N] ", "ru": "{question} [д/Н] "},
    "no_terminal": {"en": "(no terminal: treating as 'no')", "ru": "(нет терминала: считаю 'нет')"},
    "interrupted": {
        "en": "orchestra: interrupted; runs marked cancelled: {runs} (--resume continues a run)",
        "ru": "orchestra: прервано; запуски помечены отменёнными: {runs} "
        "(--resume продолжит запуск)",
    },
    "plan_title": {"en": "Plan for approval: {summary}", "ru": "План на одобрение: {summary}"},
    "plan_tests": {"en": "  tests: {items}", "ru": "  тесты: {items}"},
    "plan_risks": {"en": "  risks: {items}", "ru": "  риски: {items}"},
    "plan_ask": {
        "en": "Approve the plan? [y]es / [e]dit / [n]o, cancel: ",
        "ru": "Одобрить план? [д]а / [п]равка / [н]ет, отмена: ",
    },
    "plan_edit": {
        "en": "What should change in the plan? ",
        "ru": "Что изменить в плане? ",
    },
    "plan_no_terminal": {
        "en": "(no terminal: the plan is not approved)",
        "ru": "(нет терминала: план не одобрен)",
    },
    "repair_note": {
        "en": "Repair round {round}/{limit}: a note for the worker (Enter to skip): ",
        "ru": "Раунд исправлений {round}/{limit}: заметка для исполнителя (Enter — без неё): ",
    },
    "history_empty": {
        "en": "no runs yet; 'orchestra ask' or 'orchestra run' records them here",
        "ru": "запусков пока нет; их запишут 'orchestra ask' и 'orchestra run'",
    },
    # ---------------------------------------------------------------- hints
    "hint_auth": {
        "en": "sign in to {label} with your own plan: {login}",
        "ru": "войдите в {label} своим тарифом: {login}",
    },
    "hint_auth_generic": {
        "en": "sign in to {label} with your own plan, then run 'orchestra doctor'",
        "ru": "войдите в {label} своим тарифом, затем запустите 'orchestra doctor'",
    },
    "hint_quota": {
        "en": "the {label} limit is used up; 'orchestra status' shows when it resets. "
        "Paid overflow is never used: try another agent (--provider) or wait",
        "ru": "лимит {label} исчерпан; когда он сбросится, покажет 'orchestra status'. "
        "Платный перерасход не используется: возьмите другого агента (--provider) или подождите",
    },
    "hint_timeout": {
        "en": "the task took too long: raise --timeout or timeout_s in [providers.{section}]; "
        "a long silence before the answer is idle_timeout_s there",
        "ru": "задача шла слишком долго: увеличьте --timeout или timeout_s "
        "в [providers.{section}]; "
        "долгое молчание перед ответом — это idle_timeout_s там же",
    },
    "hint_denied": {
        "en": "{label} tried an action its access level forbids (shell, MCP tools or edits in "
        "a read-only task) and was stopped; ask it to only read and search files",
        "ru": "{label} попытался сделать запрещённое для его уровня доступа "
        "(shell, MCP-инструменты "
        "или правки в задаче только для чтения) и был остановлен; попросите его только читать "
        "и искать по файлам",
    },
    "hint_policy": {
        "en": "the request broke a safety rule; check the model/effort names and access mode",
        "ru": "запрос нарушил правило безопасности; проверьте имена модели/effort и режим доступа",
    },
    "hint_invalid_output": {
        "en": "the agent's answer was not in the expected shape; retry or pick another model",
        "ru": "ответ агента не в ожидаемом формате; повторите или выберите другую модель",
    },
    "hint_missing_binary": {
        "en": "install {label}: {install}; then 'orchestra setup' checks everything",
        "ru": "установите {label}: {install}; затем 'orchestra setup' проверит всё",
    },
    "hint_missing_binary_generic": {
        "en": "install '{name}' or set its path in the config; "
        "'orchestra doctor' shows what is found",
        "ru": "установите '{name}' или укажите путь в конфиге; "
        "что найдено, покажет 'orchestra doctor'",
    },
    "hint_config": {
        "en": "fix the file named above; 'orchestra paths' lists the config files, "
        "'orchestra init' writes a fresh one",
        "ru": "исправьте указанный файл; список конфигов — 'orchestra paths', "
        "новый файл — 'orchestra init'",
    },
    "hint_parked": {
        "en": "every suitable pool is used up or kept in reserve; 'orchestra status' shows "
        "the resets. Free agents help: 'orchestra setup' or --strategy free-first",
        "ru": "все подходящие пулы исчерпаны или в резерве; сбросы покажет 'orchestra status'. "
        "Помогут бесплатные агенты: 'orchestra setup' или --strategy free-first",
    },
    "hint_no_agent": {
        "en": "no agent fits; 'orchestra doctor' shows which CLIs are installed and signed in",
        "ru": "ни один агент не подходит; "
        "какие CLI установлены и с входом, покажет 'orchestra doctor'",
    },
    "hint_no_tests": {
        "en": "no test ran, so the code was never executed: add tests, or set [verify] commands "
        "in your user config",
        "ru": "ни один тест не запускался, код ни разу не выполнялся: добавьте тесты "
        "или задайте [verify] commands в своём файле настроек",
    },
    "lock_files_unseen": {
        "en": "Not reviewed, the critics saw only line counts: {names}",
        "ru": "Не проверено, критики видели только число строк: {names}",
    },
    "hint_tests_changed": {
        "en": "the tests pass only as this run changed them: read these edits before you merge",
        "ru": "тесты проходят только в том виде, в каком их изменил этот запуск: "
        "прочитайте эти правки, прежде чем вливать",
    },
    "hint_unproven": {
        "en": "nothing checked this result: read the whole diff before you merge it",
        "ru": "этот результат никто не проверил: прочитайте весь diff, прежде чем вливать",
    },
}


def _fields(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def check_catalog() -> list[str]:
    """Problems in :data:`MESSAGES` (missing language, mismatched fields); for tests."""
    problems: list[str] = []
    for key, texts in MESSAGES.items():
        missing = [lang for lang in LANGS if lang not in texts]
        if missing:
            problems.append(f"{key}: no {', '.join(missing)}")
            continue
        if len({frozenset(_fields(texts[lang])) for lang in LANGS}) != 1:
            problems.append(f"{key}: fields differ between languages")
    return problems


def parse(value: str | None) -> Lang | None:
    """``ru``/``ru_RU.UTF-8``/``Russian_Russia`` → ``ru``; ``auto``, empty or unknown → None."""
    if not value:
        return None
    low = value.strip().lower()
    if low.startswith(("ru", "russian")):
        return "ru"
    if low.startswith(("en", "english")):
        return "en"
    return None


def _windows_ui_lang() -> Lang | None:
    if sys.platform == "win32":
        import ctypes  # noqa: PLC0415 - Windows only

        try:
            langid = int(ctypes.windll.kernel32.GetUserDefaultUILanguage())
        except (AttributeError, OSError):
            return None
        return _WINDOWS_PRIMARY.get(langid & 0x3FF)
    else:
        return None


def detect(environ: Mapping[str, str] | None = None) -> Lang:
    """``ORCHESTRA_LANG``, then the POSIX locale variables, then the system UI language."""
    env = os.environ if environ is None else environ
    for name in (LANG_VAR, "LC_ALL", "LC_MESSAGES", "LANG"):
        found = parse(env.get(name))
        if found is not None:
            return found
    found = _windows_ui_lang()
    if found is not None:
        return found
    with contextlib.suppress(ValueError):
        found = parse(locale.getlocale()[0])
    return found or "en"


def resolve(choice: str | None, environ: Mapping[str, str] | None = None) -> Lang:
    """The ``--lang`` value: an explicit language wins, ``auto``/None detects."""
    return parse(choice) or detect(environ)


def current() -> Lang:
    return _current.get()


@contextlib.contextmanager
def using(lang: Lang) -> Generator[None]:
    token = _current.set(lang)
    try:
        yield
    finally:
        _current.reset(token)


def t(key: str, **fields: object) -> str:
    """The message ``key`` in the current language (English if a text is missing)."""
    texts = MESSAGES[key]
    text = texts.get(current()) or texts["en"]
    return text.format(**fields) if fields else text
