"use strict";
// ai-orchestra window. Every text from Python is shown with textContent (agents wrote
// some of it): this file never uses innerHTML, eval or inline handlers, and the page's
// CSP allows no other script.

const I18N = {
  en: {
    no_project: "No project folder", choose_folder: "Choose folder…", task_label: "Task or question",
    ask: "Ask", council: "Council", review: "Review", fix: "Fix", feature: "Build feature",
    race: "Race", escalate: "Escalation", batch: "Multiple tasks", estimate: "Estimate",
    resume: "Resume", start_race: "Start race", start_escalate: "Start escalation", start_batch: "Start tasks",
    run_estimate: "Run estimate", mode_label: "Mode", tier_label: "Start tier", parallel_label: "Parallel (1–8)",
    agents_label: "Agents (2–4 different vendors)", no_agents: "Refresh limits to load agents.",
    need_racers: "Select 2 to 4 ready agents from different vendors.",
    batch_hint: "One task per line, or blocks separated by a blank line. Optional prefix: mode: task.",
    estimate_title: "Estimate (no agent called)", est_role: "Role / Agent", est_pool: "Pool",
    est_calls: "Calls", est_cost: "Cost", est_change: "Estimated share", est_after: "After",
    opt_confirm: "Ask before edits, checks and commit", opt_plan: "Approve the plan first",
    hint_kinds: "Ask, Council and Review only read the project. Fix, Build feature, Race, Escalation and Multiple tasks work in separate git worktrees and branches; your checkout changes only when you merge.",
    limits: "Limits", history: "History", refresh: "Refresh", loading: "Loading…", close: "Close",
    cancel: "Stop", stopping: "Stopping…", yes: "Allow", no: "Refuse", approve: "Approve",
    revise: "Revise", cancel_run: "Cancel run", revise_note: "What should the planner change?",
    plan_title: "Plan for review", plan_steps: "Steps", plan_tests: "Tests", plan_risks: "Risks",
    diff: "Diff", merge: "Merge branch", merge_winner: "Merge winner",
    merge_q: "Merge into {into}?\nFolder: {repo}\nNothing is pushed.",
    merge_passed: "fits, the checks of the merged code pass",
    "merge_no-tests": "fits, but no test ran on the merged code",
    "merge_tests-changed": "fits, but it passes only the tests that these runs changed",
    "merge_files-changed": "fits, but the checks or the setup rewrite files of the project",
    "merge_failed-before": "fits; the checks fail, but they failed without it too",
    merge_conflict: "left out: conflict", merge_broken: "left out: the checks fail with it",
    merge_all: "Check together and merge", not_merged: "Nothing was merged",
    merged: "Merged into {into}: commit {commit}", branch: "Branch", commit: "Commit", notes: "Notes",
    findings: "Findings", answer: "Answer", synthesis: "Synthesis", agreements: "Agreements",
    disagreements: "Disagreements", risks: "Risks", recommendation: "Recommendation",
    checks_failed: "Checks failed", checks_none: "No test ran", no_runs: "No runs yet",
    proof_both: "Checked by tests and by a critic of another vendor",
    proof_tests: "Checked by tests; no review",
    proof_review: "Reviewed by a critic of another vendor; no test backs it",
    unseen: "Not reviewed, the critic saw only line counts: {names}",
    proof_changed: "The tests pass only as this run changed them; the original ones do not",
    proof_none: "Nothing checked this result: no test ran and no critic reviewed it",
    merge_unproven: "This result is not proven. Read the diff first. Merge anyway?",
    merge_anyway: "Merge unchecked work",
    no_pools: "No providers enabled", unknown: "unknown", resets: "resets in {t}",
    as_of: "cached", steps: "Steps", log: "Log", run: "Run", truncated: "Diff is cut; see all with: {cmd}",
    need_text: "Write the task or question first.", need_project: "Choose a project folder first.",
    confirm_edit: "Let the agent edit files?", confirm_verify: "Run the checks (agent-written code)?",
    confirm_commit: "Commit the result to the run's branch?",
    confirm_risky: "Risky change: go on anyway?", go_anyway: "Go on anyway", tried: "via {who}",
    status_running: "running", status_done: "done", status_failed: "failed",
    status_cancelled: "cancelled", status_error: "error", status_parked: "parked",
    status_skipped: "skipped", paid: "paid credits possible", cancel_word: "Cancel",
    task_tag: "Task #{n}", agent_tag: "Agent: {who}", no_data: "no data",
    race_winner: "Winner", race_decided_by: "Decided by", race_reason: "Reason",
    race_previous: "Previously: #{id} ({by})", race_judge: "Judge", race_excluded: "Excluded",
    race_col_agent: "Agent", race_col_status: "Status", race_col_proof: "Proof",
    race_col_repairs: "Repairs", race_col_diff: "Diff", race_col_time: "Time",
    race_col_cost: "Quota", race_col_notes: "Notes", race_col_actions: "Actions",
    pick_winner: "Pick winner", pick_winner_q: "Choose {racer} (#{id}) as the race winner?\nThis does not change its proof level.",
    winner_updated: "Winner updated to #{id}", excluded_none: "none",
    escalate_winner: "Solved on tier {tier} (#{id})", escalate_none: "No tier solved the task.",
    batch_summary: "Tasks: {counts}", result_retry: "Could not load result; retrying…",
    vendor_busy: "vendor already selected", agent_blocked: "blocked",
    proof_short_both: "tests+review", proof_short_tests: "tests",
    proof_short_review: "review", proof_short_changed: "tests-changed", proof_short_none: "none",
    decided_tests: "tests", decided_walkover: "walkover", decided_judge: "judge",
    decided_fallback: "fallback", decided_person: "person",
    tier_quick: "quick", tier_standard: "standard",
  },
  ru: {
    no_project: "Папка проекта не выбрана", choose_folder: "Выбрать папку…", task_label: "Задача или вопрос",
    ask: "Спросить", council: "Совет", review: "Ревью", fix: "Починить", feature: "Сделать фичу",
    race: "Гонка", escalate: "Эскалация", batch: "Несколько задач", estimate: "Оценить",
    resume: "Продолжить", start_race: "Запустить гонку", start_escalate: "Запустить эскалацию", start_batch: "Запустить задачи",
    run_estimate: "Рассчитать", mode_label: "Режим", tier_label: "Начальная ступень", parallel_label: "Одновременно (1–8)",
    agents_label: "Агенты (2–4 разных вендоров)", no_agents: "Обновите лимиты, чтобы загрузить агентов.",
    need_racers: "Выберите от 2 до 4 готовых агентов разных вендоров.",
    batch_hint: "По одной задаче на строку или блоками через пустую строку. Необязательный префикс: mode: задача.",
    estimate_title: "Оценка (ни один агент не вызывался)", est_role: "Роль / Агент", est_pool: "Пул",
    est_calls: "Вызовы", est_cost: "Стоимость", est_change: "Доля лимита", est_after: "После",
    opt_confirm: "Спрашивать перед правкой, проверкой и коммитом", opt_plan: "Сначала одобрить план",
    hint_kinds: "«Спросить», «Совет» и «Ревью» только читают проект. «Починить», «Сделать фичу», «Гонка», «Эскалация» и «Несколько задач» работают в отдельных git worktree и ветках; ваша копия меняется только после слияния.",
    limits: "Лимиты", history: "История", refresh: "Обновить", loading: "Загрузка…", close: "Закрыть",
    cancel: "Остановить", stopping: "Останавливаю…", yes: "Разрешить", no: "Запретить", approve: "Одобрить",
    revise: "Переделать", cancel_run: "Отменить запуск", revise_note: "Что изменить в плане?",
    plan_title: "План на проверку", plan_steps: "Шаги", plan_tests: "Тесты", plan_risks: "Риски",
    diff: "Diff", merge: "Влить ветку", merge_winner: "Влить победителя",
    merge_q: "Влить в {into}?\nПапка: {repo}\nНичего не отправляется (push не делается).",
    merge_passed: "подходит, проверки слитого кода проходят",
    "merge_no-tests": "подходит, но на слитом коде не запустился ни один тест",
    "merge_tests-changed": "подходит, но проходят только тесты, изменённые этими запусками",
    "merge_files-changed": "подходит, но проверки или setup переписывают файлы проекта",
    "merge_failed-before": "подходит; проверки падают, но падали и без него",
    merge_conflict: "оставлен в стороне: конфликт", merge_broken: "оставлен в стороне: с ним проверки падают",
    merge_all: "Проверить вместе и влить", not_merged: "Ничего не влито",
    merged: "Влито в {into}: коммит {commit}", branch: "Ветка", commit: "Коммит", notes: "Заметки",
    findings: "Замечания", answer: "Ответ", synthesis: "Итог", agreements: "Согласны",
    disagreements: "Расходятся", risks: "Риски", recommendation: "Рекомендация",
    checks_failed: "Проверки не прошли", checks_none: "Ни один тест не запускался", no_runs: "Запусков пока нет",
    proof_both: "Проверено тестами и критиком другого вендора",
    proof_tests: "Проверено тестами, ревью не было",
    proof_review: "Проверено критиком другого вендора, но не тестами",
    unseen: "Не проверено, критик видел только число строк: {names}",
    proof_changed: "Тесты проходят только в изменённом виде, исходные не проходят",
    proof_none: "Результат никто не проверил: тесты не запускались, ревью не было",
    merge_unproven: "Этот результат не доказан. Сначала прочитайте diff. Всё равно влить?",
    merge_anyway: "Влить непроверенное",
    no_pools: "Нет включённых провайдеров", unknown: "неизвестно", resets: "сброс через {t}",
    as_of: "из кэша", steps: "Шаги", log: "Журнал", run: "Запуск", truncated: "Diff обрезан; весь: {cmd}",
    need_text: "Сначала напишите задачу или вопрос.", need_project: "Сначала выберите папку проекта.",
    confirm_edit: "Разрешить агенту править файлы?", confirm_verify: "Запустить проверки (код написан агентом)?",
    confirm_commit: "Закоммитить результат в ветку запуска?",
    confirm_risky: "Рискованное изменение: всё равно продолжить?", go_anyway: "Всё равно продолжить", tried: "через {who}",
    status_running: "идёт", status_done: "готово", status_failed: "не удалось",
    status_cancelled: "отменено", status_error: "ошибка", status_parked: "отложено",
    status_skipped: "пропущено", paid: "возможны платные кредиты", cancel_word: "Отмена",
    task_tag: "Задача #{n}", agent_tag: "Агент: {who}", no_data: "нет данных",
    race_winner: "Победитель", race_decided_by: "Кто решил", race_reason: "Причина",
    race_previous: "Ранее: #{id} ({by})", race_judge: "Судья", race_excluded: "Исключены",
    race_col_agent: "Агент", race_col_status: "Статус", race_col_proof: "Proof",
    race_col_repairs: "Раунды", race_col_diff: "Diff", race_col_time: "Время",
    race_col_cost: "Лимит", race_col_notes: "Замечания", race_col_actions: "Действия",
    pick_winner: "Выбрать победителем", pick_winner_q: "Выбрать {racer} (#{id}) победителем гонки?\nУровень доказательства (proof) при этом не изменится.",
    winner_updated: "Победитель изменён на #{id}", excluded_none: "нет",
    escalate_winner: "Решено на ступени {tier} (#{id})", escalate_none: "Ни одна ступень не решила задачу.",
    batch_summary: "Задачи: {counts}", result_retry: "Не удалось забрать результат; повторяю…",
    vendor_busy: "вендор уже выбран", agent_blocked: "заблокирован",
    proof_short_both: "тесты+ревью", proof_short_tests: "тесты",
    proof_short_review: "ревью", proof_short_changed: "тесты изменены", proof_short_none: "нет",
    decided_tests: "тесты", decided_walkover: "единственный", decided_judge: "судья",
    decided_fallback: "резервное правило", decided_person: "человек",
    tier_quick: "quick", tier_standard: "standard",
  },
};

let lang = "en";
function t(key, vars) {
  let text = (I18N[lang] && I18N[lang][key]) || I18N.en[key] || key;
  for (const [name, value] of Object.entries(vars || {})) text = text.split("{" + name + "}").join(String(value));
  return text;
}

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
function toast(message, kind) {
  const box = byId("toast");
  box.textContent = message;
  box.className = "toast" + (kind === "info" ? " info" : "");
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
  activePanel: null,
  raceSelected: new Set(),
};

function showProject(project) {
  state.project = project;
  const chip = byId("project-name");
  chip.textContent = project ? project.name : t("no_project");
  chip.title = project ? project.path : "";
}

// ------------------------------------------------------------------- limits
function percent(value) { return Math.round(value * 100) + "%"; }

async function refreshPools() {
  const box = byId("pools");
  box.textContent = t("loading");
  const result = await call("pools");
  if (!result.ok) { box.textContent = ""; return; }
  state.agents = Array.isArray(result.agents) ? result.agents : [];
  if (state.activePanel === "race") renderWorkflowPanel();
  clear(box);
  box.classList.remove("muted");
  if (!result.pools.length) box.append(el("div", { class: "muted", text: t("no_pools") }));
  for (const pool of result.pools) {
    const head = el("div", { class: "pool-head" },
      el("span", { class: "pool-name", title: pool.provider + (pool.pool ? " · " + pool.pool : "") },
        pool.provider + (pool.pool ? " · " + pool.pool : "")),
      pool.state ? el("span", { class: "badge " + pool.state, title: pool.reason || "", text: pool.state }) : null);
    const item = el("div", { class: "pool" }, head);
    for (const win of pool.windows) {
      const bar = el("div", { class: "bar" });
      if (win.used === null) bar.classList.add("unknown");
      else {
        const fill = el("div");
        fill.style.width = Math.min(100, Math.max(0, win.used * 100)) + "%";
        bar.append(fill);
        if (win.used >= 0.95) bar.classList.add("full");
        else if (win.used >= 0.7) bar.classList.add("high");
      }
      item.append(el("div", { class: "bar-row" },
        el("span", { text: win.kind }), bar,
        el("span", { class: "muted", text: win.used === null ? t("unknown") : percent(win.used) +
          (win.resets_in ? " · " + win.resets_in : "") })));
    }
    if (pool.error) item.append(el("div", { class: "pool-note", text: pool.error }));
    if (!pool.fresh && !pool.error) item.append(el("div", { class: "pool-note", text: t("as_of") }));
    if (pool.paid && pool.paid.length) item.append(el("div", { class: "pool-note", text: t("paid") + ": " + pool.paid.join("; ") }));
    box.append(item);
  }
}

// ------------------------------------------------------------------ history
async function refreshHistory() {
  const box = byId("history");
  const result = await call("history", 30);
  if (!result.ok) return;
  clear(box);
  if (!result.runs.length) box.append(el("div", { class: "muted", text: t("no_runs") }));
  for (const run of result.runs) {
    const open = () => openRun(run.id);
    box.append(el("div", {
      class: "run",
      title: run.task,
      role: "button",
      tabindex: "0",
      onclick: open,
      onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } },
    },
      el("span", { class: "muted", text: "#" + run.id }),
      el("div", {},
        el("div", { class: "run-task", text: run.task || run.mode }),
        el("div", { class: "run-meta", text: run.mode + " · " + run.created + (run.cost ? " · " + run.cost : "") })),
      el("span", { class: "badge " + run.status, text: run.status })));
  }
}

// --------------------------------------------------------- workflow panels
function modeOptions(writesOnly) {
  const list = state.modes.filter((m) => !writesOnly || m.writes);
  if (!list.length) {
    return writesOnly
      ? [{ name: "auto" }, { name: "fix" }, { name: "refactor" }, { name: "test" }, { name: "docs" }]
      : [{ name: "fix" }, { name: "auto" }, { name: "refactor" }, { name: "test" }, { name: "docs" }, { name: "plan" }, { name: "research" }];
  }
  return list;
}

function makeModeSelect(id, writesOnly, preferred) {
  const sel = el("select", { id });
  const options = modeOptions(writesOnly);
  for (const item of options) {
    const opt = el("option", { value: item.name, text: item.name });
    if (item.name === preferred) opt.selected = true;
    sel.append(opt);
  }
  return sel;
}

function toggleWorkflowPanel(panelName) {
  state.activePanel = state.activePanel === panelName ? null : panelName;
  for (const btn of document.querySelectorAll(".workflow-toggle")) {
    btn.classList.toggle("active", btn.dataset.panel === state.activePanel);
  }
  renderWorkflowPanel();
}

function selectedRacers() {
  return Array.from(state.raceSelected);
}

function renderWorkflowPanel() {
  const box = byId("workflow-panel");
  clear(box);
  if (!state.activePanel) { box.classList.add("hidden"); return; }
  box.classList.remove("hidden");

  if (state.activePanel === "race") {
    const modeSel = makeModeSelect("wf-race-mode", true, "auto");
    const chosenVendors = new Map();
    for (const a of state.agents) {
      if (state.raceSelected.has(a.provider)) chosenVendors.set(a.vendor, a.provider);
    }
    const agentsBox = el("div", { class: "agent-list" });
    if (!state.agents.length) {
      agentsBox.append(el("span", { class: "muted", text: t("no_agents") }));
    } else {
      for (const agent of state.agents) {
        const checked = state.raceSelected.has(agent.provider);
        const sameVendor = chosenVendors.has(agent.vendor) && chosenVendors.get(agent.vendor) !== agent.provider;
        const disabled = !agent.ready || (!checked && (sameVendor || state.raceSelected.size >= 4));
        const input = el("input", {
          type: "checkbox",
          checked: checked ? "checked" : false,
          disabled: disabled ? "disabled" : false,
          onchange: () => {
            if (input.checked) state.raceSelected.add(agent.provider);
            else state.raceSelected.delete(agent.provider);
            renderWorkflowPanel();
          },
        });
        const labelText = agent.provider + " (" + agent.vendor + ")" +
          (!agent.ready ? " · " + t("agent_blocked") : sameVendor ? " · " + t("vendor_busy") : "");
        agentsBox.append(el("label", {
          class: "agent-chip" + (disabled && !checked ? " disabled" : ""),
          title: agent.reason || "",
        }, input, el("span", { text: labelText })));
      }
    }
    box.append(
      el("div", { class: "field-row" }, el("label", {}, el("span", { text: t("mode_label") }), modeSel)),
      el("div", { class: "muted", text: t("agents_label") }),
      agentsBox,
      el("div", { class: "row-actions" },
        el("button", { type: "button", class: "primary", text: t("start_race"), onclick: () => startRace(modeSel.value) }),
        el("button", { type: "button", text: t("estimate"), onclick: () => runEstimate("race", { mode: modeSel.value, racers: selectedRacers() }) })),
    );
    return;
  }

  if (state.activePanel === "escalate") {
    const modeSel = makeModeSelect("wf-esc-mode", true, "auto");
    const tierSel = el("select", { id: "wf-esc-tier" });
    for (const tier of state.tiers) tierSel.append(el("option", { value: tier, text: t("tier_" + tier) }));
    box.append(
      el("div", { class: "field-row" },
        el("label", {}, el("span", { text: t("mode_label") }), modeSel),
        el("label", {}, el("span", { text: t("tier_label") }), tierSel)),
      el("div", { class: "row-actions" },
        el("button", { type: "button", class: "primary", text: t("start_escalate"), onclick: () => startEscalate(modeSel.value, tierSel.value) }),
        el("button", { type: "button", text: t("estimate"), onclick: () => runEstimate("escalate", { mode: modeSel.value, start: tierSel.value }) })),
    );
    return;
  }

  if (state.activePanel === "batch") {
    const modeSel = makeModeSelect("wf-batch-mode", false, "fix");
    const parInput = el("input", {
      id: "wf-batch-parallel", type: "number", min: "1", max: String(state.maxParallel), value: "2",
    });
    box.append(
      el("div", { class: "field-row" },
        el("label", {}, el("span", { text: t("mode_label") }), modeSel),
        el("label", {}, el("span", { text: t("parallel_label") }), parInput)),
      el("p", { class: "hint muted", text: t("batch_hint") }),
      el("div", { class: "row-actions" },
        el("button", { type: "button", class: "primary", text: t("start_batch"), onclick: () => startBatch(modeSel.value, parseInt(parInput.value, 10)) }),
        el("button", { type: "button", text: t("estimate"), onclick: () => runEstimate("batch", { mode: modeSel.value, parallel: parseInt(parInput.value, 10) || 1 }) })),
    );
    return;
  }

  if (state.activePanel === "estimate") {
    const modeSel = makeModeSelect("wf-est-mode", false, "fix");
    box.append(
      el("div", { class: "field-row" },
        el("label", {}, el("span", { text: t("mode_label") }), modeSel),
        el("button", { type: "button", class: "primary", text: t("run_estimate"), onclick: () => runEstimate("run", { mode: modeSel.value }) })),
    );
  }
}

async function runEstimate(kind, options) {
  if (!state.project) { toast(t("need_project")); return; }
  const text = byId("task").value;
  if (kind === "race" && (!options.racers || options.racers.length < 2 || options.racers.length > 4)) {
    toast(t("need_racers")); return;
  }
  if (kind === "batch" && !text.trim()) { toast(t("need_text")); return; }
  const box = byId("estimate-box");
  box.classList.remove("hidden");
  clear(box).append(el("div", { class: "muted", text: t("loading") }));
  const result = await call("estimate", kind, text, options || {});
  if (!result.ok) { box.classList.add("hidden"); return; }
  renderEstimate(result.estimate);
}

function renderEstimate(est) {
  const box = byId("estimate-box");
  clear(box);
  box.classList.remove("hidden");
  box.append(el("div", { class: "panel-head" },
    el("h2", { text: t("estimate_title") + " — " + est.title }),
    el("button", { type: "button", class: "ghost", text: t("close"), onclick: () => box.classList.add("hidden") })));

  const callTable = el("table", { class: "est-table" },
    el("thead", {}, el("tr", {},
      el("th", { text: t("est_role") }),
      el("th", { text: t("est_pool") }),
      el("th", { text: t("est_calls") }),
      el("th", { text: t("est_cost") }))),
    el("tbody", {}, ...est.calls.map((c) => el("tr", {},
      el("td", { text: c.label + ": " + c.role }),
      el("td", { text: c.pool }),
      el("td", { text: c.calls }),
      el("td", { text: c.cost })))));
  box.append(el("div", { class: "table-wrap" }, callTable));

  if (est.pools && est.pools.length) {
    const poolTable = el("table", { class: "est-table" },
      el("thead", {}, el("tr", {},
        el("th", { text: t("est_pool") }),
        el("th", { text: t("est_change") }),
        el("th", { text: t("est_after") }))),
      el("tbody", {}, ...est.pools.map((p) => el("tr", {},
        el("td", { text: p.provider + " · " + p.pool }),
        el("td", { text: p.change }),
        el("td", { text: p.after || t("no_data") })))));
    box.append(el("div", { class: "table-wrap" }, poolTable));
  }
  const notes = list(t("notes"), est.notes);
  if (notes) box.append(notes);
  if (est.not_counted) box.append(el("p", { class: "hint muted", text: est.not_counted }));
}

// --------------------------------------------------------------- operations
function statusText(status) { return t("status_" + status) === "status_" + status ? status : t("status_" + status); }

function isGroupedKind(kind) {
  return kind === "race" || kind === "escalate" || kind === "batch";
}

function opCard(op) {
  let card = state.ops.get(op.id);
  if (card) return card;
  const node = el("div", { class: "panel op running" });
  const badge = el("span", { class: "badge running" });
  const stop = el("button", { type: "button", class: "ghost danger", text: t("cancel") });
  stop.addEventListener("click", async () => {
    stop.disabled = true;
    stop.textContent = t("stopping");
    await call("cancel", op.id);
  });
  const grouped = isGroupedKind(op.kind);
  const steps = el("div", { class: grouped ? "steps grouped" : "steps" });
  const log = el("pre", { class: "log" });
  const questions = el("div");
  const result = el("div", { class: "result" });
  node.append(el("div", { class: "op-head" },
    el("span", { class: "badge", text: t(op.kind) }),
    el("span", { class: "op-title", text: op.title }), badge, stop), steps, questions, log, result);
  byId("ops").prepend(node);
  card = {
    id: op.id, kind: op.kind, grouped, node, badge, stop, steps, log, questions, result,
    stepNodes: new Map(), stepRows: new Map(), lines: 0, status: null,
    resultLoaded: false, resultLoading: false,
  };
  state.ops.set(op.id, card);
  return card;
}

function ensureStepRow(card, runId, label) {
  let row = card.stepRows.get(runId);
  if (!row) {
    if (!card.grouped) {
      card.grouped = true;
      card.steps.className = "steps grouped";
      for (const [key, chip] of card.stepNodes) {
        const rid = Number(key.split(":")[0]);
        if (!card.stepRows.has(rid)) {
          const rLabel = el("span", { class: "step-row-label", text: "#" + rid });
          const rChips = el("div", { class: "step-row-chips" });
          const rNode = el("div", { class: "step-row" }, rLabel, rChips);
          card.stepRows.set(rid, { node: rNode, label: rLabel, chips: rChips });
          card.steps.append(rNode);
        }
        card.stepRows.get(rid).chips.append(chip);
      }
      row = card.stepRows.get(runId);
    }
    if (!row) {
      const rLabel = el("span", { class: "step-row-label", text: label || "#" + runId });
      const rChips = el("div", { class: "step-row-chips" });
      const rNode = el("div", { class: "step-row" }, rLabel, rChips);
      row = { node: rNode, label: rLabel, chips: rChips };
      card.stepRows.set(runId, row);
      card.steps.append(rNode);
    }
  }
  if (label) {
    row.label.textContent = label;
    row.label.title = label;
  }
  return row;
}

function addLine(card, text) {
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
    case "activity": addLine(card, "· " + event.who + ": " + event.text); break;
    case "run":
      addLine(card, "▶ " + t("run") + " #" + event.run + " (" + event.mode + ")");
      if (card.grouped || event.parent || event.task) {
        ensureStepRow(card, event.run, "#" + event.run + " " + event.mode);
      }
      break;
    case "label":
      ensureStepRow(card, event.run, event.text);
      break;
    case "step": {
      const key = event.run + ":" + event.index;
      let chip = card.stepNodes.get(key);
      if (!chip) {
        chip = el("span", { class: "step" });
        card.stepNodes.set(key, chip);
        if (card.grouped || event.task) ensureStepRow(card, event.run).chips.append(chip);
        else card.steps.append(chip);
      }
      chip.className = "step " + event.status;
      chip.textContent = event.step;
      chip.title = event.text || "";
      break;
    }
    case "finished": addLine(card, "■ #" + event.run + ": " + event.status); break;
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
    card.node.className = "panel op " + op.status;
    card.badge.className = "badge " + op.status;
    card.badge.textContent = statusText(op.status);
    if (op.status !== "running") {
      card.stop.classList.add("hidden");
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
      el("span", { class: "sev " + f.severity, text: f.severity }),
      el("span", { text: f.title + (f.where && f.where !== ":0" ? " — " + f.where : "") }),
      f.detail ? el("div", { class: "muted text", text: f.detail }) : null,
      f.suggestion ? el("div", { class: "text", text: "→ " + f.suggestion }) : null)));
}

// What backs a finished result (ADR 0015); a check mark only when tests really ran.
const PROOFS = {
  "tests+review": ["✓ ", "proof_both"], tests: ["✓ ", "proof_tests"],
  review: ["○ ", "proof_review"], none: ["⚠ ", "proof_none"],
  "tests-changed": ["⚠ ", "proof_changed"],
};
const PROOF_SHORT = {
  "tests+review": "proof_short_both", tests: "proof_short_tests",
  review: "proof_short_review", "tests-changed": "proof_short_changed",
  none: "proof_short_none",
};
function proofView(proof) {
  if (!Object.hasOwn(PROOFS, proof)) return null;
  const [mark, key] = PROOFS[proof];
  return el("div", { class: "proof " + (mark === "✓ " ? "tested" : "untested"), text: mark + t(key) });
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
    opCard({ id: result.op, kind: "resume", title: t("run") + " #" + runId });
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
  const winnerText = data.winner ? "#" + data.winner + (data.winner_branch ? " · " + data.winner_branch : "") : t("no_data");
  summary.append(
    el("div", {}, el("strong", { text: t("race_winner") + ": " }), winnerText),
    el("div", {}, el("strong", { text: t("race_decided_by") + ": " }),
      decidedLabel(data.decided_by) + (data.judge ? " (" + t("race_judge") + ": " + data.judge + ")" : "")),
    el("div", {}, el("strong", { text: t("race_reason") + ": " }), data.reason || t("no_data")),
  );
  if (data.previous_winner) {
    summary.append(el("div", {
      class: "muted",
      text: t("race_previous", { id: data.previous_winner, by: decidedLabel(data.previous_decided_by) }),
    }));
  }
  box.append(summary);

  const table = el("table", { class: "race-table" },
    el("thead", {}, el("tr", {},
      el("th", { text: t("race_col_agent") }),
      el("th", { text: t("race_col_status") }),
      el("th", { text: t("race_col_proof") }),
      el("th", { text: t("race_col_repairs") }),
      el("th", { text: t("race_col_diff") }),
      el("th", { text: t("race_col_time") }),
      el("th", { text: t("race_col_cost") }),
      el("th", { text: t("race_col_notes") }),
      el("th", { text: t("race_col_actions") }))),
    el("tbody", {}, ...(data.racers || []).map((r) => {
      const diffText = r.diff ? r.diff.files + "f +" + r.diff.added + " −" + r.diff.removed : t("no_data");
      const actCell = el("div", { class: "race-actions" });
      if (r.branch) actCell.append(el("button", { type: "button", text: t("diff"), onclick: () => showDiff(r.run_id) }));
      if (r.choosable && data.race_id) {
        actCell.append(el("button", {
          type: "button",
          text: t("pick_winner"),
          onclick: async () => {
            if (!(await ask(t("pick_winner_q", { racer: r.racer, id: r.run_id }), t("pick_winner")))) return;
            const picked = await call("race_choose", data.race_id, r.run_id, "");
            if (picked.ok) {
              toast(t("winner_updated", { id: r.run_id }), "info");
              if (onUpdate) onUpdate(picked.race);
              else renderRace(box, picked.race, onUpdate);
              refreshHistory();
            }
          },
        }));
      }
      if (r.resumable) actCell.append(el("button", { type: "button", text: t("resume"), onclick: () => resumeRun(r.run_id) }));
      return el("tr", { class: r.winner ? "winner-row" : "" },
        el("td", { class: "nowrap" },
          r.winner ? el("span", { class: "badge done", text: "★ " }) : null,
          r.racer + " (#" + r.run_id + ")"),
        el("td", { class: "nowrap" }, el("span", { class: "badge " + r.status, text: statusText(r.status) })),
        el("td", { class: "nowrap", text: proofShort(r.proof) }),
        el("td", { class: "nowrap", text: String(r.repairs) }),
        el("td", { class: "nowrap", text: diffText }),
        el("td", { class: "nowrap", text: r.time || t("no_data") }),
        el("td", { class: "nowrap", text: r.cost || t("no_data") }),
        el("td", { class: "notes-cell", text: r.notes && r.notes.length ? r.notes.join("; ") : t("no_data") }),
        el("td", {}, actCell));
    })));
  box.append(el("div", { class: "table-wrap" }, table));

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
    text: r.winner ? t("escalate_winner", { tier: r.winner_tier, id: r.winner }) : t("escalate_none"),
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
        el("strong", { text: "#" + item.index }),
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
    if (r.tried && r.tried.length) box.append(el("div", { class: "muted", text: t("tried", { who: r.tried.join(" → ") }) }));
    box.append(el("pre", { class: "text", text: r.ok ? r.text : r.error }));
  } else if (r.type === "council") {
    for (const m of r.members) {
      box.append(el("div", { class: "section-title", text: m.label + " — " + m.role + (m.confidence ? " (" + m.confidence + ")" : "") }));
      box.append(el("pre", { class: "text", text: m.answer || m.error || "" }));
    }
    if (r.synthesis) {
      box.append(el("div", { class: "section-title", text: t("synthesis") + (r.synthesizer ? " — " + r.synthesizer : "") }),
        list(t("agreements"), r.synthesis.agreements) || "",
        list(t("disagreements"), r.synthesis.disagreements) || "",
        list(t("risks"), r.synthesis.risks) || "",
        el("div", { class: "section-title", text: t("recommendation") }),
        el("pre", { class: "text", text: r.synthesis.recommendation }));
    } else if (r.synthesis_error) box.append(el("div", { class: "muted", text: r.synthesis_error }));
  } else if (r.type === "review") {
    for (const c of r.critics) {
      box.append(el("div", { class: "section-title", text: c.role + (c.verdict ? " — " + c.verdict : "") }),
        el("pre", { class: "text", text: c.summary || c.error || "" }));
    }
    if (r.unseen && r.unseen.length) box.append(el("div", { class: "text", text: "⚠ " + t("unseen", { names: r.unseen.join(", ") }) }));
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
    else if (r.checks === "failed") box.append(el("div", { text: "✗ " + t("checks_failed") }));
    else if (r.checks === "no-tests") box.append(el("div", { text: "⚠ " + t("checks_none") }));
    if (r.branch) box.append(el("div", { class: "muted", text: t("branch") + ": " + r.branch + (r.commit ? " · " + t("commit") + ": " + r.commit : "") }));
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
  if (q.role) tags.append(el("span", { class: "q-tag", text: t("agent_tag", { who: q.role }) }));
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
      el("span", { class: "muted", text: q.role + " · " + q.target })));
    const risky = q.action === "risky";
    if (risky) box.append(el("pre", { class: "text", text: q.question }));
    box.append(el("div", { class: "row-actions" },
      el("button", { type: "button", class: risky ? "danger" : "primary",
        text: t(risky ? "go_anyway" : "yes"), onclick: () => send("yes") }),
      el("button", { type: "button", text: t("no"), onclick: () => send("no") })));
  } else {
    const note = el("textarea", { rows: 2, placeholder: t("revise_note") });
    box.append(el("p", {}, el("strong", { text: t("plan_title") + " (#" + q.run + ", v" + q.revision + ")" })),
      el("pre", { class: "text", text: q.summary }),
      list(t("plan_steps"), q.steps.map((s) => el("div", { class: "text" },
        el("strong", { text: s.title }), s.files.length ? " [" + s.files.join(", ") + "]" : "",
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

async function start(kind) {
  const text = byId("task").value;
  if (!state.project) { toast(t("need_project")); return; }
  if (kind !== "review" && !text.trim()) { toast(t("need_text")); return; }
  const options = { confirm: byId("opt-confirm").checked, plan: byId("opt-plan").checked };
  const result = await call("start", kind, text, options);
  if (result.ok) {
    opCard({ id: result.op, kind, title: text.trim().split("\n")[0].slice(0, 120) || t(kind) });
  }
}

async function startRace(mode) {
  const text = byId("task").value;
  if (!state.project) { toast(t("need_project")); return; }
  if (!text.trim()) { toast(t("need_text")); return; }
  const racers = selectedRacers();
  if (racers.length < 2 || racers.length > 4) { toast(t("need_racers")); return; }
  const options = { mode, racers, confirm: byId("opt-confirm").checked, plan: byId("opt-plan").checked };
  const result = await call("start", "race", text, options);
  if (result.ok) {
    opCard({ id: result.op, kind: "race", title: text.trim().split("\n")[0].slice(0, 120) });
  }
}

async function startEscalate(mode, startTier) {
  const text = byId("task").value;
  if (!state.project) { toast(t("need_project")); return; }
  if (!text.trim()) { toast(t("need_text")); return; }
  const options = { mode, start: startTier, confirm: byId("opt-confirm").checked, plan: byId("opt-plan").checked };
  const result = await call("start", "escalate", text, options);
  if (result.ok) {
    opCard({ id: result.op, kind: "escalate", title: text.trim().split("\n")[0].slice(0, 120) });
  }
}

async function startBatch(mode, parallel) {
  const text = byId("task").value;
  if (!state.project) { toast(t("need_project")); return; }
  if (!text.trim()) { toast(t("need_text")); return; }
  const count = Number.isInteger(parallel) ? parallel : 1;
  const options = { mode, parallel: count, confirm: byId("opt-confirm").checked };
  const result = await call("start", "batch", text, options);
  if (result.ok) {
    opCard({ id: result.op, kind: "batch", title: text.trim().split("\n")[0].slice(0, 120) });
  }
}

// ------------------------------------------------------------------- drawer
function openDrawer(title) {
  byId("drawer-title").textContent = title;
  byId("drawer").classList.remove("hidden");
  return clear(byId("drawer-body"));
}
function closeDrawer() { byId("drawer").classList.add("hidden"); }

async function openRun(runId) {
  const body = openDrawer(t("run") + " #" + runId);
  const result = await call("run_detail", runId);
  if (!result.ok) return;
  const run = result.run;
  body.append(el("div", {}, el("span", { class: "badge " + run.status, text: run.status }), " ",
    el("span", { class: "muted", text: run.mode })));
  body.append(el("pre", { class: "text", text: run.task }));
  if (run.is_race) {
    const raceBox = el("div", {});
    raceBox.append(el("div", { class: "muted", text: t("loading") }));
    body.append(raceBox);
    const raceRes = await call("race_detail", runId);
    if (raceRes.ok) renderRace(raceBox, raceRes.race);
    else clear(raceBox);
  }
  if (run.branch) body.append(el("div", { class: "muted", text: t("branch") + ": " + run.branch + (run.commit ? " · " + t("commit") + ": " + run.commit : "") + (run.merged ? " · " + run.merged : "") }));
  const proof = proofView(run.proof);
  if (proof) body.append(proof);
  const actions = runActions(run.id, run.branch, run.commit && run.status === "done" ? run.commit : null, run.merged, run.resumable);
  if (actions) body.append(actions);
  if (run.steps.length) {
    body.append(el("div", { class: "section-title", text: t("steps") }));
    for (const step of run.steps) {
      body.append(el("div", {}, el("span", { class: "step " + step.status, text: step.kind }), " ",
        el("span", { class: "muted", text: step.detail })));
    }
  }
  body.append(el("div", { class: "section-title", text: t("log") }));
  const log = el("pre", { class: "log" });
  log.style.maxHeight = "50vh";
  body.append(log);
  let after = 0;
  for (let page = 0; page < 20; page += 1) {
    const lines = await call("run_log", runId, after);
    if (!lines.ok) break;
    for (const line of lines.lines) log.append(document.createTextNode("#" + line.run + "  " + line.text + "\n"));
    if (lines.cursor === after) break;
    after = lines.cursor;
  }
}

async function showDiff(runId) {
  const body = openDrawer(t("diff") + " #" + runId);
  body.append(el("div", { class: "muted", text: t("loading") }));
  const result = await call("diff", runId);
  clear(body);
  if (!result.ok) return;
  body.append(el("div", { class: "muted", text: t("branch") + ": " + result.branch }));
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
  opCard({ id: result.op, kind: "merge", title: runIds.map((id) => "#" + id).join(", ") });
  closeDrawer();
}

function mergeSteps(steps) {
  return el("ul", {}, ...steps.map((s) => el("li", {},
    (s.fate === "merged" ? "✓ " : "✗ ") + "#" + s.run + ": " +
      t(s.fate === "merged" ? "merge_" + s.outcome : "merge_" + s.fate),
    s.detail ? el("div", { class: "muted text", text: s.detail }) : null)));
}

// -------------------------------------------------------------------- setup
function applyI18n() {
  document.documentElement.lang = lang;
  for (const node of document.querySelectorAll("[data-i18n]")) node.textContent = t(node.dataset.i18n);
  byId("task").placeholder = t("task_label");
  showProject(state.project);
  if (state.activePanel) renderWorkflowPanel();
}

function wire() {
  for (const button of document.querySelectorAll(".action")) {
    button.addEventListener("click", () => start(button.dataset.kind));
  }
  for (const button of document.querySelectorAll(".workflow-toggle")) {
    button.addEventListener("click", () => toggleWorkflowPanel(button.dataset.panel));
  }
  byId("choose").addEventListener("click", async () => {
    const result = await call("choose_folder");
    if (result.ok && result.project) showProject(result.project);
  });
  byId("refresh-pools").addEventListener("click", refreshPools);
  byId("refresh-history").addEventListener("click", refreshHistory);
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
