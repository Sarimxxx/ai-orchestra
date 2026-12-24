"use strict";
// ai-orchestra window. Every text from Python is shown with textContent (agents wrote
// some of it): this file never uses innerHTML, eval or inline handlers, and the page's
// CSP allows no other script.

const I18N = {
  en: {
    other_language: "По-русски", no_project: "No project folder", choose_folder: "Choose another folder",
    ask: "Ask", council: "Several opinions", review: "Check my changes", fix: "Fix", feature: "Build",
    race: "Race", escalate: "Cheap first", batch: "List of tasks", estimate: "What will it cost?",
    what_fix: "Fix", what_feature: "Build", what_ask: "Ask", what_review: "Check my changes",
    what_label: "What to do", how_label: "Who works", how_one: "One agent", how_race: "Race",
    how_escalate: "Cheap first", how_batch: "List of tasks", how_answer: "One answer", how_council: "Several opinions",
    place_fix: "What is broken, and how should it work?",
    place_feature: "What should appear in the project?",
    place_ask: "What do you want to know about the project?",
    place_batch: "One task per line. A line can start with its own mode, for example  test: cover parse() with tests",
    note_fix: "First a test that shows the bug, then the fix. The work happens in a separate copy: your files change only when you merge the result.",
    note_feature: "First a plan, then code and checks. The work happens in a separate copy: your files change only when you merge the result.",
    note_ask: "One agent reads the project and answers. It changes nothing.",
    note_council: "Agents of different vendors answer independently, then one of them sums up. Nothing is changed.",
    note_review: "An agent reads what you have changed and not committed yet, and lists what looks wrong. It changes nothing.",
    note_race: "Several agents solve the same task, each in its own copy. The tests pick the winner; you can pick another one.",
    note_escalate: "A cheap model tries first. A stronger one steps in only if the tests still fail.",
    note_batch: "Every task gets its own copy and its own result.",
    go_fix: "Fix", go_feature: "Build", go_ask: "Ask", go_council: "Ask several", go_review: "Check",
    go_race: "Start the race", go_escalate: "Start", go_batch: "Start the tasks",
    mode_label: "Mode", tier_label: "Start with", parallel_label: "At the same time",
    mode_auto: "build", mode_fix: "fix", mode_refactor: "refactor", mode_test: "write tests",
    mode_docs: "write docs", mode_plan: "plan only", mode_research: "research",
    part_cheap: "Cheap model", part_strong: "Stronger model", part_task: "Each task",
    step_plan: "Plan", step_repro: "Test for the bug", step_implement: "Code", step_verify: "Tests",
    step_review: "Review", step_baseline: "Tests before", step_tests: "New tests", step_docs: "Docs",
    step_research: "Research", step_answer: "Answer", step_answers: "Answers", step_sum: "Summary",
    step_read: "Reads the changes", step_findings: "Findings", step_merge: "Merge, if you agree", step_commit: "Commit",
    step_expect: "Test fails", step_repair: "Repair",
    resume: "Continue", no_agents: "The agents appear once the limits are read.",
    need_racers: "Pick 2 to 4 agents of different vendors.",
    estimate_title: "What it will cost", est_role: "Who", est_pool: "Limit",
    est_calls: "Calls", est_cost: "Cost of one", est_change: "Share of the limit", est_after: "Used after",
    opt_confirm: "Ask me before edits and commits", opt_plan: "Show me the plan first",
    limits: "What is left", history: "Runs", refresh: "Refresh", loading: "Loading…", close: "Close",
    cancel: "Stop", stopping: "Stopping…", yes: "Allow", no: "Do not allow", approve: "Go ahead",
    revise: "Change the plan", cancel_run: "Cancel the run", revise_note: "What should be different?",
    plan_title: "The plan", plan_steps: "Steps", plan_tests: "Tests", plan_risks: "Risks",
    diff: "See the changes", merge: "Merge", merge_winner: "Merge the winner",
    merge_q: "Merge into {into}?\nFolder: {repo}\nNothing is pushed.",
    merge_passed: "fits, the tests pass on the merged code",
    "merge_no-tests": "fits, but no test ran on the merged code",
    "merge_tests-changed": "fits, but it passes only the tests that these runs changed",
    "merge_files-changed": "fits, but the checks or the setup rewrite files of the project",
    "merge_failed-before": "fits; the checks fail, but they failed without it too",
    merge_conflict: "left out: it conflicts", merge_broken: "left out: the checks fail with it",
    merge_all: "Check together and merge", not_merged: "Nothing was merged",
    merged: "Merged into {into}, commit {commit}", branch: "Branch", commit: "commit", notes: "Notes",
    findings: "Findings", synthesis: "Summary", agreements: "They agree",
    disagreements: "They disagree", risks: "Risks", recommendation: "Recommendation",
    checks_failed: "The tests fail", checks_none: "No test ran", no_runs: "Your runs will be listed here.",
    proof_both: "Proven by tests and by a review from another vendor",
    proof_tests: "Proven by tests. Nobody reviewed it",
    proof_review: "Reviewed by another vendor, but no test backs it",
    unseen: "Not reviewed, the reviewer saw only line counts: {names}",
    proof_changed: "The tests pass only as this run changed them. The original ones fail",
    proof_none: "Not proven: no test ran and nobody reviewed it",
    merge_unproven: "This result is not proven. Look at the changes first. Merge anyway?",
    merge_anyway: "Merge unproven work",
    no_pools: "No agent is switched on", unknown: "unknown",
    left: "{n} left", win_5h: "5 h", win_weekly: "week", win_reset: "Renews in {t}", win_renewed: "renewed",
    pool_stale: "As of {when}", pool_renewed: "Renewed since {when}, not read yet", pool_later: "{names}: shown after the first task", pool_save: "saving", pool_blocked: "closed",
    today: "today", steps: "Steps", log: "Log", run: "Run", truncated: "The list is cut. All of it: {cmd}",
    need_text: "Write the task first.", need_project: "Choose a project folder first.",
    confirm_edit: "Let the agent edit files?", confirm_verify: "Run the tests? They are partly written by the agent.",
    confirm_commit: "Save the result as a commit in its own branch?",
    confirm_risky: "This change is risky. Go on anyway?", go_anyway: "Go on anyway", tried: "Tried: {who}",
    status_running: "working", status_done: "done", status_failed: "did not work out",
    status_cancelled: "stopped", status_error: "error", status_parked: "waits for the limit",
    status_skipped: "skipped", paid: "may cost money", cancel_word: "Cancel",
    task_tag: "Task {n}", agent_tag: "{who}", no_data: "no data",
    race_winner: "Winner", race_decided_by: "Decided by", race_reason: "Why",
    race_previous: "Before that: run {id}, decided by {by}", race_judge: "judge", race_excluded: "Did not take part",
    race_col_agent: "Agent", race_col_status: "State", race_col_proof: "Proven by",
    race_col_repairs: "Repairs", race_col_diff: "Changed", race_col_time: "Time",
    race_col_cost: "Limit", race_col_notes: "Notes",
    diff_size: "{files} files, +{added} −{removed}",
    diff_short: "Changes", pick_short: "Choose",
    role_planner: "Plan", role_worker: "Code", role_critic: "Review", role_judge: "Judge", role_scout: "Reading",
    pick_winner: "Make it the winner", pick_winner_q: "Make {racer} the winner?\nWhat proves its result stays the same.",
    winner_updated: "Run {id} is the winner now",
    escalate_winner: "Solved by the model “{tier}”", escalate_none: "No model solved the task",
    batch_summary: "Tasks: {counts}", result_retry: "The result did not load. Trying again…",
    vendor_busy: "same vendor as another one", agent_blocked: "limit used up",
    proof_short_both: "tests and review", proof_short_tests: "tests",
    proof_short_review: "review", proof_short_changed: "changed tests", proof_short_none: "nothing",
    decided_tests: "the tests", decided_walkover: "no rival left", decided_judge: "a judge",
    decided_fallback: "fewer repairs, smaller change", decided_person: "you",
    tier_quick: "a quick model", tier_standard: "a standard model",
    sev_critical: "Critical", sev_high: "Serious", sev_medium: "Worth fixing", sev_low: "Minor",
  },
  ru: {
    other_language: "In English", no_project: "Папка не выбрана", choose_folder: "Выбрать другую папку",
    ask: "Вопрос", council: "Несколько мнений", review: "Проверка моих изменений", fix: "Починить", feature: "Сделать новое",
    race: "Гонка", escalate: "Сначала дешёвый", batch: "Список задач", estimate: "Сколько это займёт?",
    what_fix: "Починить", what_feature: "Сделать новое", what_ask: "Спросить", what_review: "Проверить мои изменения",
    what_label: "Что сделать", how_label: "Кто работает", how_one: "Один агент", how_race: "Гонка",
    how_escalate: "Сначала дешёвый", how_batch: "Список задач", how_answer: "Один ответ", how_council: "Несколько мнений",
    place_fix: "Что сломано и как должно работать?",
    place_feature: "Что должно появиться в проекте?",
    place_ask: "Что вы хотите узнать о проекте?",
    place_batch: "По одной задаче на строку. Строка может начинаться со своего режима, например  test: покрой parse() тестами",
    note_fix: "Сначала тест, который показывает ошибку, потом исправление. Работа идёт в отдельной копии: ваши файлы изменятся, только когда вы вольёте результат.",
    note_feature: "Сначала план, потом код и проверки. Работа идёт в отдельной копии: ваши файлы изменятся, только когда вы вольёте результат.",
    note_ask: "Один агент читает проект и отвечает. Ничего не меняет.",
    note_council: "Агенты разных вендоров отвечают независимо, потом один подводит итог. Ничего не меняют.",
    note_review: "Агент прочитает то, что вы изменили и ещё не закоммитили, и перечислит, что выглядит неправильно. Ничего не меняет.",
    note_race: "Несколько агентов решают одну задачу, каждый в своей копии. Победителя выбирают тесты, вы можете выбрать другого.",
    note_escalate: "Сначала пробует дешёвая модель. Сильная подключается, только если тесты всё ещё падают.",
    note_batch: "У каждой задачи своя копия проекта и свой результат.",
    go_fix: "Починить", go_feature: "Сделать", go_ask: "Спросить", go_council: "Спросить нескольких", go_review: "Проверить",
    go_race: "Начать гонку", go_escalate: "Начать", go_batch: "Начать задачи",
    mode_label: "Режим", tier_label: "Начать с", parallel_label: "Одновременно",
    mode_auto: "сделать новое", mode_fix: "починить", mode_refactor: "привести в порядок", mode_test: "написать тесты",
    mode_docs: "написать документацию", mode_plan: "только план", mode_research: "исследовать",
    part_cheap: "Дешёвая модель", part_strong: "Модель сильнее", part_task: "Каждая задача",
    step_plan: "План", step_repro: "Тест на ошибку", step_implement: "Код", step_verify: "Тесты",
    step_review: "Ревью", step_baseline: "Тесты до правок", step_tests: "Новые тесты", step_docs: "Документация",
    step_research: "Исследование", step_answer: "Ответ", step_answers: "Ответы", step_sum: "Общий вывод",
    step_read: "Читает изменения", step_findings: "Замечания", step_merge: "Слияние, если вы согласны", step_commit: "Коммит",
    step_expect: "Тест падает", step_repair: "Исправление",
    resume: "Продолжить", no_agents: "Агенты появятся, когда загрузятся лимиты.",
    need_racers: "Выберите от 2 до 4 агентов разных вендоров.",
    estimate_title: "Сколько это займёт", est_role: "Кто", est_pool: "Лимит",
    est_calls: "Вызовов", est_cost: "Цена одного", est_change: "Доля лимита", est_after: "Будет занято",
    opt_confirm: "Спрашивать перед правками и коммитом", opt_plan: "Сначала показать план",
    limits: "Осталось лимита", history: "Запуски", refresh: "Обновить", loading: "Загружаю…", close: "Закрыть",
    cancel: "Остановить", stopping: "Останавливаю…", yes: "Разрешить", no: "Не разрешать", approve: "Начинать",
    revise: "Изменить план", cancel_run: "Отменить запуск", revise_note: "Что сделать по-другому?",
    plan_title: "План", plan_steps: "Шаги", plan_tests: "Тесты", plan_risks: "Риски",
    diff: "Посмотреть изменения", merge: "Влить", merge_winner: "Влить победителя",
    merge_q: "Влить в {into}?\nПапка: {repo}\nНа GitHub ничего не отправляется.",
    merge_passed: "подходит, на слитом коде тесты проходят",
    "merge_no-tests": "подходит, но на слитом коде не запустился ни один тест",
    "merge_tests-changed": "подходит, но проходят только тесты, изменённые этими запусками",
    "merge_files-changed": "подходит, но проверки или setup переписывают файлы проекта",
    "merge_failed-before": "подходит; проверки падают, но падали и без него",
    merge_conflict: "оставлен в стороне: конфликт", merge_broken: "оставлен в стороне: с ним проверки падают",
    merge_all: "Проверить вместе и влить", not_merged: "Ничего не влито",
    merged: "Влито в {into}, коммит {commit}", branch: "Ветка", commit: "коммит", notes: "Заметки",
    findings: "Замечания", synthesis: "Общий вывод", agreements: "Согласны",
    disagreements: "Расходятся", risks: "Риски", recommendation: "Рекомендация",
    checks_failed: "Тесты не проходят", checks_none: "Ни один тест не запустился", no_runs: "Здесь появятся ваши запуски.",
    proof_both: "Доказано тестами и ревью другого вендора",
    proof_tests: "Доказано тестами. Ревью не было",
    proof_review: "Есть ревью другого вендора, но тестами не подтверждено",
    unseen: "Не проверено, ревьюер видел только число строк: {names}",
    proof_changed: "Тесты проходят только в изменённом виде. Исходные падают",
    proof_none: "Не доказано: тесты не запускались, ревью не было",
    merge_unproven: "Этот результат не доказан. Сначала посмотрите изменения. Всё равно влить?",
    merge_anyway: "Влить недоказанное",
    no_pools: "Ни один агент не включён", unknown: "неизвестно",
    left: "{n}", win_5h: "5 часов", win_weekly: "неделя", win_reset: "Обновится через {t}", win_renewed: "новый",
    pool_stale: "Данные: {when}", pool_renewed: "Обновился, свежих данных нет ({when})", pool_later: "{names}: станет видно после первой задачи", pool_save: "бережём", pool_blocked: "закрыт",
    today: "сегодня", steps: "Шаги", log: "Журнал", run: "Запуск", truncated: "Список обрезан. Целиком: {cmd}",
    need_text: "Сначала опишите задачу.", need_project: "Сначала выберите папку проекта.",
    confirm_edit: "Разрешить агенту править файлы?", confirm_verify: "Запустить тесты? Часть кода в них написал агент.",
    confirm_commit: "Сохранить результат коммитом в отдельной ветке?",
    confirm_risky: "Это рискованное изменение. Всё равно продолжить?", go_anyway: "Всё равно продолжить", tried: "Пробовали: {who}",
    status_running: "работает", status_done: "готово", status_failed: "не получилось",
    status_cancelled: "остановлено", status_error: "ошибка", status_parked: "ждёт лимита",
    status_skipped: "пропущено", paid: "может стоить денег", cancel_word: "Отмена",
    task_tag: "Задача {n}", agent_tag: "{who}", no_data: "нет данных",
    race_winner: "Победитель", race_decided_by: "Кто решил", race_reason: "Почему",
    race_previous: "До этого: запуск {id}, решил {by}", race_judge: "судья", race_excluded: "Не участвовали",
    race_col_agent: "Агент", race_col_status: "Состояние", race_col_proof: "Чем доказано",
    race_col_repairs: "Исправлений", race_col_diff: "Изменено", race_col_time: "Время",
    race_col_cost: "Лимит", race_col_notes: "Заметки",
    diff_size: "файлов: {files}, +{added} −{removed}",
    diff_short: "Изменения", pick_short: "Выбрать",
    role_planner: "План", role_worker: "Код", role_critic: "Ревью", role_judge: "Судья", role_scout: "Чтение",
    pick_winner: "Сделать победителем", pick_winner_q: "Сделать победителем {racer}?\nТо, чем доказан результат, не изменится.",
    winner_updated: "Теперь победитель: запуск {id}",
    escalate_winner: "Решила модель «{tier}»", escalate_none: "Ни одна модель не решила задачу",
    batch_summary: "Задачи: {counts}", result_retry: "Результат не загрузился. Пробую ещё раз…",
    vendor_busy: "тот же вендор уже выбран", agent_blocked: "лимит кончился",
    proof_short_both: "тесты и ревью", proof_short_tests: "тесты",
    proof_short_review: "ревью", proof_short_changed: "изменённые тесты", proof_short_none: "ничем",
    decided_tests: "тесты", decided_walkover: "соперников не осталось", decided_judge: "судья",
    decided_fallback: "меньше исправлений и правок", decided_person: "вы",
    tier_quick: "быстрой модели", tier_standard: "обычной модели",
    sev_critical: "Критично", sev_high: "Серьёзно", sev_medium: "Стоит исправить", sev_low: "Мелочь",
  },
};

let lang = "en";
function has(key) { return Object.hasOwn(I18N.en, key); }
function t(key, vars) {
  let text = (I18N[lang] && I18N[lang][key]) ?? I18N.en[key] ?? key;
  for (const [name, value] of Object.entries(vars || {})) text = text.split("{" + name + "}").join(String(value));
  return text;
}
// A word of the engine in the person's language, or the word itself if it has no translation.
function word(prefix, name) { return has(prefix + name) ? t(prefix + name) : name; }

function el(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "onclick") node.addEventListener("click", value);
    else if (key === "onchange") node.addEventListener("change", value);
    else if (key === "onkeydown") node.addEventListener("keydown", value);
    else node.setAttribute(key, String(value));
  }
  for (const child of children) {
    if (child === null || child === undefined || child === false) continue;
    node.append(typeof child === "string" || typeof child === "number" ? document.createTextNode(String(child)) : child);
  }
  return node;
}
const byId = (id) => document.getElementById(id);
const clear = (node) => { while (node.firstChild) node.removeChild(node.firstChild); return node; };

let toastTimer = null;
function toast(message) {
  const box = byId("toast");
  box.textContent = message;
  box.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.add("hidden"), 8000);
}

async function call(name, ...args) {
  try {
    const result = await window.pywebview.api[name](...args);
    if (!result || !result.ok) toast((result && result.error) || "error");
    return result || { ok: false };
  } catch (err) {
    toast(String((err && err.message) || err));
    return { ok: false };
  }
}

// ------------------------------------------------------------------ state
const state = {
  cursor: 0,
  ops: new Map(),
  project: null,
  polling: false,
  modes: [],
  tiers: ["quick", "standard"],
  maxParallel: 8,
  agents: [],
  pools: null,
  runs: null,
  what: "fix",
  how: { fix: "one", feature: "one", ask: "answer" },
  mode: null, // of a race, an escalation or a list; null: what the first row says
  tier: "quick",
  parallel: 2,
  raceSelected: new Set(),
};

function showProject(project) {
  state.project = project;
  const name = byId("project-name");
  name.textContent = project ? project.name : t("no_project");
  name.title = project ? project.path : "";
}

// ------------------------------------------------------------------- words
const PROVIDERS = { codex: "Codex", "claude-code": "Claude", antigravity: "Gemini", copilot: "Copilot", opencode: "OpenCode" };
function providerName(name) { return Object.hasOwn(PROVIDERS, name) ? PROVIDERS[name] : name; }
// "codex:gpt-6.2-sol@medium" is Codex to a person; the full name stays in the tooltip.
function agentName(role) {
  const match = /^([a-z-]+)(?=[:@]|$)/.exec(role || "");
  return match && Object.hasOwn(PROVIDERS, match[1]) ? PROVIDERS[match[1]] : role;
}
function poolName(pool) {
  if (pool.provider === "antigravity" && pool.pool && !/^gemini/i.test(pool.pool)) return "Antigravity: Claude, GPT";
  return providerName(pool.provider);
}
function percent(value) { return Math.round(value * 100) + " %"; }
function span(text) {
  return lang === "ru" ? text.replace(/(\d+)d/g, "$1 д").replace(/(\d+)h/g, "$1 ч").replace(/(\d+)m\b/g, "$1 мин") : text;
}
function dayOf(date) {
  if (date.toDateString() === new Date().toDateString()) return t("today");
  return date.toLocaleDateString(lang, { day: "numeric", month: "long" });
}
function when(text) { // "2026-12-24 08:29", local time
  const date = new Date(String(text).replace(" ", "T"));
  if (Number.isNaN(date.getTime())) return text;
  return dayOf(date) + ", " + date.toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit" });
}
function modeName(mode) {
  const [kind, inner] = String(mode).split(":");
  if (inner && has(kind)) return t(kind);
  if (kind === "auto") return t("feature");
  if (["ask", "council", "review", "fix"].includes(kind)) return t(kind);
  return word("mode_", mode);
}
const STEPS = { "expect-fail": "expect", fix: "repair", repair: "repair" };
function stepName(kind) { return word("step_", Object.hasOwn(STEPS, kind) ? STEPS[kind] : kind); }

// ------------------------------------------------------------------- limits
async function refreshPools() {
  const box = byId("pools");
  if (!state.pools) box.textContent = t("loading");
  const result = await call("pools");
  if (!result.ok) { if (!state.pools) box.textContent = ""; return; }
  state.pools = result.pools;
  state.agents = Array.isArray(result.agents) ? result.agents : [];
  if (!state.raceSelected.size) preselectRacers();
  renderPools();
  renderComposer();
}

function windowView(win) {
  const renewed = win.resets_in === "now"; // the reading is older than the window
  const left = win.used === null || renewed ? null : Math.min(1, Math.max(0, 1 - win.used));
  const bar = el("div", { class: "bar" + (left === null ? "" : left <= 0.05 ? " out" : left <= 0.3 ? " low" : "") });
  if (left !== null) {
    const fill = el("div");
    fill.style.width = left * 100 + "%";
    bar.append(fill);
  }
  const amount = renewed ? t("win_renewed") : left === null ? t("unknown") : t("left", { n: percent(left) });
  return el("div", { class: "window", title: win.resets_in && !renewed ? t("win_reset", { t: span(win.resets_in) }) : "" },
    bar, word("win_", win.kind) + ": " + amount);
}

function renderPools() {
  const box = clear(byId("pools"));
  if (!state.pools.length) box.append(el("div", { text: t("no_pools") }));
  const later = [];
  for (const pool of state.pools) {
    if (!pool.windows.length && (!pool.error || pool.error.startsWith("no data yet"))) { later.push(poolName(pool)); continue; }
    const seen = pool.observed_at ? dayOf(new Date(pool.observed_at)) : "";
    const renewed = pool.windows.length > 0 && pool.windows.every((win) => win.resets_in === "now");
    const closed = pool.state === "save" || pool.state === "blocked";
    const item = el("div", { class: "pool", title: pool.reason || "" },
      el("div", { class: "pool-head" },
        el("span", { class: "pool-name", title: pool.provider + (pool.pool ? ": " + pool.pool : ""), text: poolName(pool) }),
        closed ? el("span", { class: "pool-state " + pool.state, text: t("pool_" + pool.state) }) : null));
    if (pool.windows.length && !renewed) item.append(el("div", { class: "windows" }, ...pool.windows.map(windowView)));
    if (pool.error) item.append(el("div", { class: "pool-note", text: pool.error }));
    else if (seen && (renewed || !pool.fresh)) {
      item.append(el("div", { class: "pool-note", text: t(renewed ? "pool_renewed" : "pool_stale", { when: seen }) }));
    }
    if (pool.paid && pool.paid.length) item.append(el("div", { class: "pool-note", text: t("paid") + ": " + pool.paid.join("; ") }));
    box.append(item);
  }
  if (later.length) box.append(el("div", { class: "pool pool-note", text: t("pool_later", { names: later.join(", ") }) }));
}

// ------------------------------------------------------------------ history
async function refreshHistory() {
  const result = await call("history", 40);
  if (!result.ok) return;
  state.runs = result.runs;
  renderHistory();
}

function renderHistory() {
  const box = clear(byId("history"));
  if (!state.runs.length) box.append(el("div", { class: "muted", text: t("no_runs") }));
  for (const run of state.runs) {
    const open = () => openRun(run.id);
    box.append(el("div", {
      class: "run",
      title: (run.task || modeName(run.mode)) + "\n" + t("run") + " " + run.id + ", " + statusText(run.status),
      role: "button",
      tabindex: "0",
      onclick: open,
      onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } },
    },
      el("span", { class: "dot " + run.status }),
      el("div", { class: "run-task", text: run.task || modeName(run.mode) }),
      el("div", { class: "run-meta", text: (run.task ? modeName(run.mode) + ", " : "") + when(run.created) +
        (run.status === "done" ? "" : ", " + statusText(run.status)) })));
  }
}

// ----------------------------------------------------------------- composer
// First what to do, then who works on it. ``kind`` is what the bridge calls the result.
const WHAT = ["fix", "feature", "ask", "review"];
const HOW = { fix: ["one", "race", "escalate", "batch"], feature: ["one", "race", "escalate", "batch"], ask: ["answer", "council"], review: [] };

function kind() {
  const how = state.how[state.what];
  if (state.what === "ask") return how === "council" ? "council" : "ask";
  if (state.what === "review" || how === "one") return state.what;
  return how;
}
function modeOfWhat() { return state.mode || (state.what === "fix" ? "fix" : "auto"); }

function choice(items, chosen, label, pick) {
  return items.map((item) => el("button", {
    type: "button", role: "radio", "aria-checked": item === chosen, onclick: () => { pick(item); renderComposer(); }, text: label(item),
  }));
}

function modeSelect() {
  const writes = kind() !== "batch"; // a list may hold tasks that only read
  const known = state.modes.filter((m) => !writes || m.writes).map((m) => m.name);
  const names = known.length ? known : ["auto", "fix", "refactor", "test", "docs"];
  const select = el("select", { onchange: () => { state.mode = select.value; renderComposer(); } });
  for (const name of names) {
    const option = el("option", { value: name, text: word("mode_", name) });
    if (name === modeOfWhat()) option.selected = true;
    select.append(option);
  }
  return el("label", {}, t("mode_label"), select);
}

function renderHow() {
  const box = clear(byId("how"));
  const options = HOW[state.what];
  if (options.length) {
    box.append(el("div", { class: "segments", role: "radiogroup", "aria-label": t("how_label") },
      ...choice(options, state.how[state.what], (h) => t("how_" + h), (h) => { state.how[state.what] = h; state.mode = null; })));
  }
  const chosen = kind();
  if (["race", "escalate", "batch"].includes(chosen)) box.append(modeSelect());
  if (chosen === "escalate") {
    const tiers = el("select", { onchange: () => { state.tier = tiers.value; } });
    for (const tier of state.tiers) {
      const option = el("option", { value: tier, text: word("tier_", tier) });
      if (tier === state.tier) option.selected = true;
      tiers.append(option);
    }
    box.append(el("label", {}, t("tier_label"), tiers));
  }
  if (chosen === "batch") {
    const count = el("input", {
      type: "number", min: "1", max: String(state.maxParallel), value: String(state.parallel),
      onchange: () => {
        state.parallel = Math.min(state.maxParallel, Math.max(1, parseInt(count.value, 10) || 1));
        count.value = String(state.parallel);
      },
    });
    box.append(el("label", {}, t("parallel_label"), count));
  }
}

// The score before it is played: who will do what, in which order.
const PLANNED = {
  auto: ["plan", "implement", "verify", "review"], fix: ["repro", "implement", "verify", "review"],
  refactor: ["baseline", "plan", "implement", "verify", "review"], test: ["tests", "verify", "review"],
  docs: ["docs", "verify", "review"], plan: ["plan"], research: ["research"],
};
function note(name, status, title) { return el("li", { class: "note" + (status ? " " + status : ""), title: title || "", text: name }); }
function part(name, steps, extra) {
  return el("div", { class: "part" + (name ? "" : " alone") + ((extra && extra.off) ? " off" : "") },
    name ? el("div", { class: "part-name", title: (extra && extra.title) || "" }, name) : null, steps);
}
function planned(names) { return el("ol", { class: "notes" }, ...names.map((name) => note(stepName(name)))); }

function preselectRacers() {
  const vendors = new Set();
  for (const agent of state.agents) {
    if (state.raceSelected.size === 2) break;
    if (agent.ready && !vendors.has(agent.vendor)) { vendors.add(agent.vendor); state.raceSelected.add(agent.provider); }
  }
}

function raceParts(steps) {
  if (!state.agents.length) return [el("div", { class: "muted", text: t("no_agents") })];
  const vendors = new Map();
  for (const a of state.agents) if (state.raceSelected.has(a.provider)) vendors.set(a.vendor, a.provider);
  return state.agents.map((agent) => {
    const checked = state.raceSelected.has(agent.provider);
    const taken = !checked && vendors.has(agent.vendor);
    const off = !checked && (!agent.ready || taken || state.raceSelected.size >= 4);
    const input = el("input", {
      type: "checkbox", checked: checked ? "checked" : false, disabled: off ? "disabled" : false,
      onchange: () => {
        if (input.checked) state.raceSelected.add(agent.provider);
        else state.raceSelected.delete(agent.provider);
        renderComposer();
      },
    });
    const why = !agent.ready ? t("agent_blocked") : taken ? t("vendor_busy") : "";
    return part(el("label", {}, input, providerName(agent.provider)),
      checked ? planned(steps) : el("div", { class: "part-why", text: why }), { off: !checked, title: agent.reason || agent.provider });
  });
}

function renderScore() {
  const box = clear(byId("score"));
  const chosen = kind();
  const mode = ["race", "escalate", "batch"].includes(chosen) ? modeOfWhat() : chosen === "fix" ? "fix" : "auto";
  const steps = PLANNED[mode] || ["implement", "verify", "review"];
  if (chosen === "ask") return; // one answer has no order to show
  if (chosen === "council") box.append(part(null, planned(["answers", "sum"])));
  else if (chosen === "review") box.append(part(null, planned(["read", "findings"])));
  else if (chosen === "race") box.append(...raceParts(steps.filter((s) => s !== "review" && s !== "plan")));
  else if (chosen === "escalate") {
    box.append(part(t("part_cheap"), planned(steps)), part(t("part_strong"), planned(steps.filter((s) => s !== "plan" && s !== "repro"))));
  } else if (chosen === "batch") box.append(part(t("part_task"), planned(steps)));
  else box.append(part(null, planned([...steps, "merge"])));
}

function expand() { document.querySelector(".composer").classList.remove("compact"); }

function renderComposer() {
  clear(byId("what")).append(...choice(WHAT, state.what, (w) => t("what_" + w), (w) => { state.what = w; state.mode = null; expand(); }));
  const chosen = kind();
  const task = byId("task");
  task.classList.toggle("hidden", chosen === "review");
  task.placeholder = t("place_" + (chosen === "batch" ? "batch" : state.what === "review" ? "ask" : state.what));
  byId("what-note").textContent = t("note_" + chosen);
  renderHow();
  renderScore();
  const writes = !["ask", "council", "review"].includes(chosen);
  byId("options").style.visibility = writes ? "visible" : "hidden";
  byId("opt-plan-label").classList.toggle("hidden", chosen === "batch" || !(PLANNED[["fix", "feature"].includes(chosen) ? (chosen === "fix" ? "fix" : "auto") : modeOfWhat()] || ["plan"]).includes("plan"));
  byId("estimate").classList.toggle("hidden", !writes);
  byId("go").textContent = t("go_" + chosen);
}

async function runEstimate() {
  if (!state.project) { toast(t("need_project")); return; }
  const chosen = kind();
  const text = byId("task").value;
  const options = { race: { mode: modeOfWhat(), racers: selectedRacers() }, escalate: { mode: modeOfWhat(), start: state.tier },
    batch: { mode: modeOfWhat(), parallel: state.parallel } }[chosen] || {};
  if (chosen === "race" && !enoughRacers()) return;
  if (chosen === "batch" && !text.trim()) { toast(t("need_text")); return; }
  const box = byId("estimate-box");
  box.classList.remove("hidden");
  clear(box).append(el("div", { class: "muted", text: t("loading") }));
  const result = await call("estimate", chosen, text, options);
  if (!result.ok) { box.classList.add("hidden"); return; }
  renderEstimate(result.estimate);
}

function table(heads, rows) {
  return el("div", { class: "table-wrap" }, el("table", {},
    el("thead", {}, el("tr", {}, ...heads.map((head) => el("th", { text: head })))),
    el("tbody", {}, ...rows)));
}

function renderEstimate(est) {
  const box = clear(byId("estimate-box"));
  box.append(el("div", { class: "op-head" },
    el("div", { class: "op-title", text: t("estimate_title") }),
    el("button", { type: "button", class: "link", text: t("close"), onclick: () => box.classList.add("hidden") })));
  box.append(table([t("est_role"), t("est_pool"), t("est_calls"), t("est_cost")], est.calls.map((c) => el("tr", {},
    el("td", { title: c.role, text: word("role_", c.label) + ": " + agentName(c.role) }),
    el("td", { text: c.pool }), el("td", { text: c.calls }), el("td", { text: c.cost })))));
  if (est.pools && est.pools.length) {
    box.append(table([t("est_pool"), t("est_change"), t("est_after")], est.pools.map((p) => el("tr", {},
      el("td", { title: p.pool, text: poolName(p) }), el("td", { text: p.change }), el("td", { text: p.after || t("no_data") })))));
  }
  const notes = list(t("notes"), est.notes);
  if (notes) box.append(notes);
  if (est.not_counted) box.append(el("p", { class: "muted text", text: est.not_counted }));
}

// --------------------------------------------------------------- operations
function statusText(status) { return word("status_", status); }

function opCard(op) {
  let card = state.ops.get(op.id);
  if (card) return card;
  const badge = el("span", { class: "badge running", text: statusText("running") });
  const stop = el("button", { type: "button", text: t("cancel") });
  stop.addEventListener("click", async () => {
    stop.disabled = true;
    stop.textContent = t("stopping");
    await call("cancel", op.id);
  });
  const score = el("div", { class: "score" });
  const now = el("div", { class: "now" });
  const log = el("pre", { class: "log" });
  const journal = el("details", { class: "hidden" }, el("summary", { text: t("log") }), log);
  const questions = el("div");
  const result = el("div", { class: "result" });
  const node = el("section", { class: "op" },
    el("div", { class: "op-kind", text: t(op.kind) }),
    el("div", { class: "op-head" }, el("div", { class: "op-title", text: op.title === op.kind ? t(op.kind) : op.title }), badge, stop),
    score, now, questions, result, journal);
  byId("ops").prepend(node);
  card = {
    id: op.id, kind: op.kind, grouped: ["race", "escalate", "batch"].includes(op.kind),
    node, badge, stop, score, now, journal, log, questions, result,
    stepNodes: new Map(), parts: new Map(), lines: 0, status: null,
    resultLoaded: false, resultLoading: false,
  };
  state.ops.set(op.id, card);
  return card;
}

// One line of the score per run; its name shows only when there is more than one voice.
function partOf(card, runId, label) {
  let row = card.parts.get(runId);
  if (!row) {
    const name = el("div", { class: "part-name", text: label || t("run") + " " + runId });
    const notes = el("ol", { class: "notes" });
    row = { node: el("div", { class: "part" }, name, notes), name, notes };
    card.parts.set(runId, row);
    card.score.append(row.node);
  }
  if (label) { row.name.textContent = agentName(label); row.name.title = label; }
  const single = !card.grouped && card.parts.size === 1;
  for (const one of card.parts.values()) {
    one.node.classList.toggle("alone", single);
    one.name.classList.toggle("hidden", single);
  }
  return row;
}

function addLine(card, text) {
  card.journal.classList.remove("hidden");
  card.lines += 1;
  if (card.lines > 400) card.log.removeChild(card.log.firstChild);
  const atBottom = card.log.scrollTop + card.log.clientHeight >= card.log.scrollHeight - 4;
  card.log.append(document.createTextNode(text + "\n"));
  if (atBottom) card.log.scrollTop = card.log.scrollHeight;
}

function onEvent(event) {
  const card = state.ops.get(event.op);
  if (!card) return;
  switch (event.kind) {
    case "line": addLine(card, event.text); break;
    case "activity": {
      const text = agentName(event.who) + ": " + event.text;
      addLine(card, text);
      card.now.textContent = text.split("\n")[0];
      break;
    }
    case "run":
      addLine(card, t("run") + " " + event.run + ", " + modeName(event.mode));
      break;
    case "label": partOf(card, event.run, event.text); break;
    case "step": {
      const key = event.run + ":" + event.index;
      let node = card.stepNodes.get(key);
      if (!node) {
        node = note("");
        card.stepNodes.set(key, node);
        partOf(card, event.run).notes.append(node);
      }
      node.className = "note " + event.status;
      node.textContent = stepName(event.step);
      node.title = event.text || "";
      break;
    }
    case "finished": addLine(card, t("run") + " " + event.run + ": " + statusText(event.status)); break;
    default: break;
  }
}

async function loadResult(card, op) {
  card.resultLoading = true;
  try {
    const fetched = await window.pywebview.api.result(op.id);
    if (!fetched || !fetched.ok) {
      card.resultLoading = false;
      clear(card.result).append(el("div", { class: "muted", text: t("result_retry") }));
      return;
    }
    card.resultLoaded = true;
    card.resultLoading = false;
    showResult(card.result, { status: fetched.status, result: fetched.result, error: fetched.error });
  } catch (err) {
    card.resultLoading = false;
  }
}

function updateOp(op) {
  const card = opCard(op);
  if (card.status !== op.status) {
    card.status = op.status;
    card.badge.className = "badge " + op.status;
    card.badge.textContent = statusText(op.status);
    if (op.status !== "running") {
      card.stop.classList.add("hidden");
      card.now.textContent = "";
      clear(card.questions);
      if (op.error && !op.has_result) {
        showResult(card.result, { status: op.status, result: null, error: op.error });
      }
      refreshHistory();
    }
  }
  if (op.status !== "running" && op.has_result && !card.resultLoaded && !card.resultLoading) {
    loadResult(card, op);
  }
}

// ------------------------------------------------------------------ results
function list(title, items) {
  if (!items || !items.length) return null;
  return el("div", {}, el("div", { class: "section-title", text: title }),
    el("ul", {}, ...items.map((item) => el("li", {}, item))));
}

function findingsView(findings) {
  if (!findings || !findings.length) return null;
  return el("div", {}, el("div", { class: "section-title", text: t("findings") }),
    ...findings.map((f) => el("div", { class: "finding" },
      el("span", { class: "sev " + f.severity, text: word("sev_", f.severity) }),
      el("span", { text: f.title }), f.where && f.where !== ":0" ? el("span", { class: "muted", text: "  " + f.where }) : null,
      f.detail ? el("div", { class: "muted text", text: f.detail }) : null,
      f.suggestion ? el("div", { class: "text", text: f.suggestion }) : null)));
}

// What backs a finished result (ADR 0015); green only when tests really ran.
const PROOFS = {
  "tests+review": ["tested", "proof_both"], tests: ["tested", "proof_tests"],
  review: ["untested", "proof_review"], none: ["unproven", "proof_none"],
  "tests-changed": ["unproven", "proof_changed"],
};
const PROOF_SHORT = {
  "tests+review": "proof_short_both", tests: "proof_short_tests",
  review: "proof_short_review", "tests-changed": "proof_short_changed",
  none: "proof_short_none",
};
function proofView(proof) {
  if (!Object.hasOwn(PROOFS, proof)) return null;
  const [look, key] = PROOFS[proof];
  return el("div", { class: "proof " + look, text: t(key) });
}
function proofShort(proof) {
  if (!proof || !Object.hasOwn(PROOF_SHORT, proof)) return t("no_data");
  return t(PROOF_SHORT[proof]);
}
function decidedLabel(value) {
  if (!value) return t("no_data");
  const key = "decided_" + value;
  return t(key) === key ? value : t(key);
}

async function resumeRun(runId) {
  const opts = { confirm: byId("opt-confirm").checked, plan: byId("opt-plan").checked };
  const result = await call("resume", runId, opts);
  if (result.ok) {
    opCard({ id: result.op, kind: "resume", title: t("run") + " " + runId });
  }
}

function runActions(runId, branch, commit, merged, resumable) {
  const row = el("div", { class: "row-actions" });
  if (branch && runId) {
    row.append(el("button", { type: "button", text: t("diff"), onclick: () => showDiff(runId) }));
    if (commit && !merged) {
      row.append(el("button", { type: "button", class: "primary", text: t("merge"), onclick: () => mergeRuns([runId]) }));
    }
  }
  if (runId && resumable) {
    row.append(el("button", { type: "button", class: "primary", text: t("resume"), onclick: () => resumeRun(runId) }));
  }
  return row.childNodes.length ? row : null;
}

function renderRace(box, data, onUpdate) {
  clear(box);
  const summary = el("div", { class: "race-summary" });
  const first = (data.racers || []).find((r) => r.winner);
  const winnerText = data.winner ? (first ? agentName(first.racer) : t("run") + " " + data.winner) : t("no_data");
  summary.append(
    el("div", {}, el("strong", { text: t("race_winner") + ": " }), winnerText),
    el("div", {}, el("strong", { text: t("race_decided_by") + ": " }),
      decidedLabel(data.decided_by) + (data.judge ? ", " + t("race_judge") + " " + agentName(data.judge) : "")),
    el("div", {}, el("strong", { text: t("race_reason") + ": " }), data.reason || t("no_data")),
  );
  if (data.previous_winner) {
    summary.append(el("div", {
      class: "muted",
      text: t("race_previous", { id: data.previous_winner, by: decidedLabel(data.previous_decided_by) }),
    }));
  }
  box.append(summary);

  const heads = ["agent", "status", "proof", "repairs", "diff", "time", "cost", "notes"];
  box.append(table(heads.map((head) => t("race_col_" + head)), (data.racers || []).map((r) => {
      const diffText = r.diff ? t("diff_size", r.diff) : "";
      const actCell = el("div", { class: "race-actions" });
      if (r.branch) actCell.append(el("button", { type: "button", class: "link", text: t("diff_short"), onclick: () => showDiff(r.run_id) }));
      if (r.choosable && data.race_id) {
        actCell.append(el("button", {
          type: "button",
          class: "link",
          text: t("pick_short"),
          onclick: async () => {
            if (!(await ask(t("pick_winner_q", { racer: agentName(r.racer) }), t("pick_winner")))) return;
            const picked = await call("race_choose", data.race_id, r.run_id, "");
            if (picked.ok) {
              toast(t("winner_updated", { id: r.run_id }));
              if (onUpdate) onUpdate(picked.race);
              else renderRace(box, picked.race, onUpdate);
              refreshHistory();
            }
          },
        }));
      }
      if (r.resumable) actCell.append(el("button", { type: "button", class: "link", text: t("resume"), onclick: () => resumeRun(r.run_id) }));
      return el("tr", { class: r.winner ? "winner-row" : "" },
        el("td", { class: "nowrap", title: r.racer + ", " + t("run") + " " + r.run_id }, agentName(r.racer), actCell),
        el("td", { class: "nowrap" }, el("span", { class: "badge " + r.status, text: statusText(r.status) })),
        el("td", { class: "nowrap", text: r.proof ? proofShort(r.proof) : "" }),
        el("td", { class: "nowrap", text: String(r.repairs) }),
        el("td", { class: "nowrap", text: diffText }),
        el("td", { class: "nowrap", text: span(r.time || "").replace(/(\d+)s/g, lang === "ru" ? "$1 с" : "$1s") }),
        el("td", { class: "nowrap", text: r.cost || "" }),
        el("td", { class: "notes-cell", text: r.notes && r.notes.length ? r.notes.join("; ") : "" }),
      );
    })));

  const winnerRow = (data.racers || []).find((r) => r.winner);
  if (winnerRow && winnerRow.commit && !winnerRow.merged && !data.merged_run_id) {
    box.append(el("div", { class: "row-actions" },
      el("button", { type: "button", class: "primary", text: t("merge_winner"), onclick: () => mergeRuns([data.race_id]) })));
  }
  const excludedItems = (data.excluded || []).map((e) => e.racer + ": " + e.reason);
  if (excludedItems.length) box.append(list(t("race_excluded"), excludedItems));
  const notes = list(t("notes"), data.notes);
  if (notes) box.append(notes);
}

function renderEscalation(box, r) {
  box.append(el("div", {
    class: "race-summary",
    text: r.winner ? t("escalate_winner", { tier: r.winner_tier }) : t("escalate_none"),
  }));
  for (const rung of r.rungs || []) {
    const card = el("div", { class: "sub-card" },
      el("div", { class: "op-head" },
        el("strong", { text: rung.tier }),
        rung.worker ? el("span", { class: "muted", text: rung.worker }) : null,
        el("span", { class: "badge " + rung.status, text: statusText(rung.status) })));
    const proof = proofView(rung.proof);
    if (proof) card.append(proof);
    if (rung.skipped) card.append(el("div", { class: "muted", text: rung.skipped }));
    if (rung.error) card.append(el("div", { class: "text", text: rung.error }));
    const acts = runActions(rung.run_id, rung.branch, rung.commit, false, rung.resumable);
    if (acts) card.append(acts);
    box.append(card);
  }
  const notes = list(t("notes"), r.notes);
  if (notes) box.append(notes);
}

function renderBatch(box, r) {
  const done = (r.outcomes || []).filter((x) => x.status === "done" && x.commit).map((x) => x.run_id);
  const counts = Object.entries(r.counts || {}).map(([k, v]) => statusText(k) + ": " + v).join(", ");
  box.append(el("div", { class: "race-summary", text: t("batch_summary", { counts: counts || "0" }) }));
  for (const item of r.outcomes || []) {
    const card = el("div", { class: "sub-card" },
      el("div", { class: "op-head" },
        el("span", { class: "muted", text: String(item.index) }),
        el("span", { class: "op-title", text: item.task }),
        el("span", { class: "badge " + item.status, text: statusText(item.status) })));
    const proof = proofView(item.proof);
    if (proof) card.append(proof);
    if (item.error) card.append(el("div", { class: "text", text: item.error }));
    const acts = runActions(item.run_id, item.branch, item.commit, false, item.resumable);
    if (acts) card.append(acts);
    box.append(card);
  }
  if (done.length > 1) {
    box.append(el("div", { class: "row-actions" },
      el("button", { type: "button", class: "primary", text: t("merge_all"), onclick: () => mergeRuns(done) })));
  }
}

function showResult(box, op) {
  clear(box);
  if (op.error) { box.append(el("div", { class: "text", text: op.error })); return; }
  const r = op.result;
  if (!r) return;
  if (r.type === "ask") {
    if (r.tried && r.tried.length) box.append(el("div", { class: "muted", text: t("tried", { who: r.tried.map(agentName).join(", ") }) }));
    box.append(el("pre", { class: "text", text: r.ok ? r.text : r.error }));
  } else if (r.type === "council") {
    for (const m of r.members) {
      box.append(el("div", { class: "section-title", text: agentName(m.role) }));
      box.append(el("pre", { class: "text", text: m.answer || m.error || "" }));
    }
    if (r.synthesis) {
      box.append(el("div", { class: "section-title", text: t("synthesis") + (r.synthesizer ? ", " + agentName(r.synthesizer) : "") }),
        list(t("agreements"), r.synthesis.agreements) || "",
        list(t("disagreements"), r.synthesis.disagreements) || "",
        list(t("risks"), r.synthesis.risks) || "",
        el("div", { class: "section-title", text: t("recommendation") }),
        el("pre", { class: "text", text: r.synthesis.recommendation }));
    } else if (r.synthesis_error) box.append(el("div", { class: "muted", text: r.synthesis_error }));
  } else if (r.type === "review") {
    for (const c of r.critics) {
      box.append(el("div", { class: "section-title", text: agentName(c.role) }),
        el("pre", { class: "text", text: c.summary || c.error || "" }));
    }
    if (r.unseen && r.unseen.length) box.append(el("div", { class: "text", text: t("unseen", { names: r.unseen.join(", ") }) }));
    const found = findingsView(r.findings);
    if (found) box.append(found);
  } else if (r.type === "race") {
    renderRace(box, r);
  } else if (r.type === "escalate") {
    renderEscalation(box, r);
  } else if (r.type === "batch") {
    renderBatch(box, r);
  } else if (r.type === "merge") {
    box.append(el("div", { text: r.commit ? t("merged", { into: r.into, commit: r.commit }) : t("not_merged") }), mergeSteps(r.steps));
  } else if (r.type === "run") {
    if (r.answer) box.append(el("pre", { class: "text", text: r.answer }));
    if (r.plan) box.append(el("div", { class: "section-title", text: t("plan_title") }), el("pre", { class: "text", text: r.plan }));
    const proof = proofView(r.proof);
    if (proof) box.append(proof);
    else if (r.checks === "failed") box.append(el("div", { class: "proof unproven", text: t("checks_failed") }));
    else if (r.checks === "no-tests") box.append(el("div", { class: "proof unproven", text: t("checks_none") }));
    if (r.branch) box.append(el("div", { class: "muted", text: t("branch") + " " + r.branch + (r.commit ? ", " + t("commit") + " " + r.commit.slice(0, 9) : "") }));
    const notes = list(t("notes"), r.notes);
    if (notes) box.append(notes);
    const found = findingsView(r.findings);
    if (found) box.append(found);
    const actions = runActions(r.run_id, r.branch, r.commit, false, r.resumable);
    if (actions) box.append(actions);
  }
}

// ---------------------------------------------------------------- questions
function questionCard(q) {
  const box = el("div", { class: "question" });
  const tags = el("div", {});
  if (q.task) tags.append(el("span", { class: "q-tag", text: t("task_tag", { n: q.task }) + (q.task_title ? ": " + q.task_title : "") }));
  if (q.role) tags.append(el("span", { class: "q-tag", text: t("agent_tag", { who: agentName(q.role) }) }));
  if (tags.childNodes.length) box.append(tags);
  const send = async (answer, note) => {
    for (const b of box.querySelectorAll("button")) b.disabled = true;
    const result = await call("answer", q.id, answer, note || "");
    if (!result.ok) for (const b of box.querySelectorAll("button")) b.disabled = false;
  };
  if (q.kind === "merge") {
    box.append(el("p", { class: "text" }, el("strong", {
      text: q.unproven ? t("merge_unproven") : t("merge_q", { into: q.into, repo: q.repo }) })),
      q.unproven ? list("", q.doubts) : mergeSteps(q.steps),
      el("div", { class: "row-actions" },
        el("button", { type: "button", class: q.unproven ? "danger" : "primary",
          text: t(q.unproven ? "merge_anyway" : "merge"), onclick: () => send("yes") }),
        el("button", { type: "button", text: t("no"), onclick: () => send("no") })));
  } else if (q.kind === "confirm") {
    box.append(el("p", {}, el("strong", { text: t("confirm_" + q.action) }), " ",
      el("span", { class: "muted", text: q.target })));
    const risky = q.action === "risky";
    if (risky) box.append(el("pre", { class: "text", text: q.question }));
    box.append(el("div", { class: "row-actions" },
      el("button", { type: "button", class: risky ? "danger" : "primary",
        text: t(risky ? "go_anyway" : "yes"), onclick: () => send("yes") }),
      el("button", { type: "button", text: t("no"), onclick: () => send("no") })));
  } else {
    const note = el("textarea", { rows: 2, placeholder: t("revise_note") });
    box.append(el("p", {}, el("strong", { text: t("plan_title") + (q.revision > 1 ? " " + q.revision : "") })),
      el("pre", { class: "text", text: q.summary }),
      list(t("plan_steps"), q.steps.map((s) => el("div", { class: "text" },
        el("strong", { text: s.title }), s.files.length ? el("span", { class: "muted", text: "  " + s.files.join(", ") }) : "",
        el("div", { text: s.details })))) || "",
      list(t("plan_tests"), q.tests) || "", list(t("plan_risks"), q.risks) || "", note,
      el("div", { class: "row-actions" },
        el("button", { type: "button", class: "primary", text: t("approve"), onclick: () => send("approve") }),
        el("button", { type: "button", text: t("revise"), onclick: () => send("revise", note.value) }),
        el("button", { type: "button", class: "danger", text: t("cancel_run"), onclick: () => send("cancel") })));
  }
  return box;
}

const shownQuestions = new Map();
function showQuestions(questions, operations) {
  const open = new Set(questions.map((q) => q.id));
  for (const [id, node] of shownQuestions) {
    if (!open.has(id)) { node.remove(); shownQuestions.delete(id); }
  }
  for (const q of questions) {
    if (shownQuestions.has(q.id)) continue;
    const owner = (q.op && operations.find((op) => op.id === q.op))
      || operations.find((op) => op.status === "running" && op.runs.includes(q.run));
    const card = owner ? state.ops.get(owner.id) : null;
    const node = questionCard(q);
    shownQuestions.set(q.id, node);
    (card ? card.questions : byId("ops")).append(node);
  }
}

// --------------------------------------------------------------------- poll
async function poll() {
  if (state.polling) return;
  state.polling = true;
  try {
    const result = await window.pywebview.api.poll(state.cursor);
    if (result && result.ok) {
      for (const op of result.operations) opCard(op);
      for (const event of result.events) onEvent(event);
      state.cursor = result.cursor;
      for (const op of result.operations) updateOp(op);
      showQuestions(result.questions, result.operations);
    }
  } catch (err) {
    // the window is closing; the next poll tells
  } finally {
    state.polling = false;
    setTimeout(poll, 400);
  }
}

function selectedRacers() { return Array.from(state.raceSelected); }
function enoughRacers() {
  const count = state.raceSelected.size;
  if (count < 2 || count > 4) toast(t("need_racers"));
  return count >= 2 && count <= 4;
}

async function start() {
  const chosen = kind();
  const text = byId("task").value;
  if (!state.project) { toast(t("need_project")); return; }
  if (chosen !== "review" && !text.trim()) { toast(t("need_text")); byId("task").focus(); return; }
  if (chosen === "race" && !enoughRacers()) return;
  const options = { confirm: byId("opt-confirm").checked, plan: byId("opt-plan").checked };
  if (chosen === "race") Object.assign(options, { mode: modeOfWhat(), racers: selectedRacers() });
  if (chosen === "escalate") Object.assign(options, { mode: modeOfWhat(), start: state.tier });
  if (chosen === "batch") Object.assign(options, { mode: modeOfWhat(), parallel: state.parallel });
  const go = byId("go");
  go.disabled = true; // a second click would start the same work twice
  const result = await call("start", chosen, chosen === "review" ? "" : text, options);
  go.disabled = false;
  if (!result.ok) return;
  const title = chosen === "review" ? t("review") : text.trim().split("\n")[0].slice(0, 120);
  const card = opCard({ id: result.op, kind: chosen, title });
  byId("task").value = "";
  document.querySelector(".composer").classList.add("compact");
  card.node.scrollIntoView({ block: "nearest" });
}

// ------------------------------------------------------------------- drawer
function openDrawer(title) {
  byId("drawer-title").textContent = title;
  byId("drawer").classList.remove("hidden");
  return clear(byId("drawer-body"));
}
function closeDrawer() { byId("drawer").classList.add("hidden"); }

async function openRun(runId) {
  const body = openDrawer(t("run") + " " + runId);
  const result = await call("run_detail", runId);
  if (!result.ok) return;
  const run = result.run;
  if (run.task) byId("drawer-title").textContent = run.task.split("\n")[0].slice(0, 200);
  body.append(el("div", {}, el("span", { class: "badge " + run.status, text: statusText(run.status) }),
    el("span", { class: "muted", text: "  " + modeName(run.mode) + ", " + t("run").toLowerCase() + " " + run.id })));
  if (run.task.includes("\n") || run.task.length > 200) body.append(el("pre", { class: "text", text: run.task }));
  if (run.is_race) {
    const raceBox = el("div", {});
    raceBox.append(el("div", { class: "muted", text: t("loading") }));
    body.append(raceBox);
    const raceRes = await call("race_detail", runId);
    if (raceRes.ok) renderRace(raceBox, raceRes.race);
    else clear(raceBox);
  }
  if (run.branch) body.append(el("div", { class: "muted", text: t("branch") + " " + run.branch + (run.commit ? ", " + t("commit") + " " + run.commit.slice(0, 9) : "") + (run.merged ? ", " + run.merged : "") }));
  const proof = proofView(run.proof);
  if (proof) body.append(proof);
  const actions = runActions(run.id, run.branch, run.commit && run.status === "done" ? run.commit : null, run.merged, run.resumable);
  if (actions) body.append(actions);
  if (run.steps.length) {
    body.append(el("div", { class: "score" }, part(null,
      el("ol", { class: "notes" }, ...run.steps.map((step) => note(stepName(step.kind), step.status, step.detail))))));
    const told = run.steps.filter((step) => step.detail);
    if (told.length) {
      body.append(el("details", {}, el("summary", { text: t("steps") }),
        el("ul", {}, ...told.map((step) => el("li", {}, stepName(step.kind) + ": ", el("span", { class: "muted", text: step.detail }))))));
    }
  }
  body.append(el("div", { class: "section-title", text: t("log") }));
  const log = el("pre", { class: "log tall" });
  body.append(log);
  let after = 0;
  for (let page = 0; page < 20; page += 1) {
    const lines = await call("run_log", runId, after);
    if (!lines.ok) break;
    for (const line of lines.lines) log.append(document.createTextNode(line.text + "\n"));
    if (lines.cursor === after) break;
    after = lines.cursor;
  }
}

async function showDiff(runId) {
  const body = openDrawer(t("diff") + ", " + t("run").toLowerCase() + " " + runId);
  body.append(el("div", { class: "muted", text: t("loading") }));
  const result = await call("diff", runId);
  clear(body);
  if (!result.ok) return;
  body.append(el("div", { class: "muted", text: t("branch") + " " + result.branch }));
  body.append(el("pre", { class: "text", text: result.stat }));
  if (result.truncated) body.append(el("div", { class: "muted", text: t("truncated", { cmd: result.full }) }));
  const pre = el("pre", { class: "diff" });
  for (const line of result.diff.split("\n")) {
    let cls = "";
    if (line.startsWith("diff --git") || line.startsWith("+++") || line.startsWith("---")) cls = "file";
    else if (line.startsWith("@@")) cls = "hunk";
    else if (line.startsWith("+")) cls = "add";
    else if (line.startsWith("-")) cls = "del";
    pre.append(el("span", { class: cls, text: line + "\n" }));
  }
  body.append(pre);
}

// An in-page dialog: the answer is a click inside our own page, not a browser prompt.
function ask(text, yesLabel) {
  return new Promise((resolve) => {
    const box = byId("confirm");
    byId("confirm-text").textContent = text;
    const yes = byId("confirm-yes");
    const no = byId("confirm-no");
    yes.textContent = yesLabel;
    const done = (answer) => {
      box.classList.add("hidden");
      yes.removeEventListener("click", onYes);
      no.removeEventListener("click", onNo);
      resolve(answer);
    };
    const onYes = () => done(true);
    const onNo = () => done(false);
    yes.addEventListener("click", onYes);
    no.addEventListener("click", onNo);
    box.classList.remove("hidden");
    no.focus();
  });
}

// The merged code is checked first; the question comes as a card of this operation.
async function mergeRuns(runIds) {
  const result = await call("merge", runIds);
  if (!result.ok) return;
  opCard({ id: result.op, kind: "merge", title: t("run") + " " + runIds.join(", ") });
  closeDrawer();
}

function mergeSteps(steps) {
  return el("ul", {}, ...steps.map((s) => el("li", {},
    t("run") + " " + s.run + ": " +
      t(s.fate === "merged" ? "merge_" + s.outcome : "merge_" + s.fate),
    s.detail ? el("div", { class: "muted text", text: s.detail }) : null)));
}

// -------------------------------------------------------------------- setup
function applyI18n() {
  document.documentElement.lang = lang;
  for (const node of document.querySelectorAll("[data-i18n]")) {
    if (node.id !== "pools") node.textContent = t(node.dataset.i18n);
  }
  byId("what").setAttribute("aria-label", t("what_label"));
  byId("task").setAttribute("aria-label", t("what_label"));
  showProject(state.project);
  renderComposer();
  if (state.pools) renderPools();
  if (state.runs) renderHistory();
}

function wire() {
  byId("go").addEventListener("click", start);
  byId("task").addEventListener("focus", expand);
  byId("task").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) start(); });
  byId("estimate").addEventListener("click", runEstimate);
  byId("choose").addEventListener("click", async () => {
    const result = await call("choose_folder");
    if (result.ok && result.project) showProject(result.project);
  });
  byId("refresh-pools").addEventListener("click", refreshPools);
  byId("drawer-close").addEventListener("click", closeDrawer);
  byId("drawer").addEventListener("click", (e) => { if (e.target === byId("drawer")) closeDrawer(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });
  byId("lang").addEventListener("click", () => { lang = lang === "ru" ? "en" : "ru"; applyI18n(); });
}

async function boot() {
  wire();
  const result = await call("init");
  if (result.ok) {
    lang = result.lang === "ru" ? "ru" : "en";
    state.modes = Array.isArray(result.modes) ? result.modes : [];
    state.tiers = Array.isArray(result.tiers) ? result.tiers : ["quick", "standard"];
    state.maxParallel = Number.isInteger(result.max_parallel) ? result.max_parallel : 8;
    byId("version").textContent = "v" + result.version;
    showProject(result.project);
  }
  applyI18n();
  poll();
  refreshHistory();
  refreshPools();
}

if (window.pywebview && window.pywebview.api && window.pywebview.api.init) boot();
else window.addEventListener("pywebviewready", boot, { once: true });
