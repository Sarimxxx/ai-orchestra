"use strict";
// ai-orchestra window. Every text from Python is shown with textContent (agents wrote
// some of it): this file never uses innerHTML, eval or inline handlers, and the page's
// CSP allows no other script.

const I18N = {
  en: {
    no_project: "No project folder", choose_folder: "Choose folder…", task_label: "Task or question",
    ask: "Ask", council: "Council", review: "Review", fix: "Fix", feature: "Build feature",
    opt_confirm: "Ask before edits, checks and commit", opt_plan: "Approve the plan first",
    hint_kinds: "Ask, Council and Review only read the project. Fix and Build feature work in a separate git worktree and branch; your checkout changes only when you merge.",
    limits: "Limits", history: "History", refresh: "Refresh", loading: "Loading…", close: "Close",
    cancel: "Stop", stopping: "Stopping…", yes: "Allow", no: "Refuse", approve: "Approve",
    revise: "Revise", cancel_run: "Cancel run", revise_note: "What should the planner change?",
    plan_title: "Plan for review", plan_steps: "Steps", plan_tests: "Tests", plan_risks: "Risks",
    diff: "Diff", merge: "Merge branch", merge_q: "Merge {branch} into {into}?\nFolder: {repo}\nNothing is pushed.",
    merge_dirty: "The project has uncommitted changes: commit or stash them first.",
    merged: "Merged: commit {commit}", branch: "Branch", commit: "Commit", notes: "Notes",
    findings: "Findings", answer: "Answer", synthesis: "Synthesis", agreements: "Agreements",
    disagreements: "Disagreements", risks: "Risks", recommendation: "Recommendation",
    checks_failed: "Checks failed", checks_none: "No test ran", no_runs: "No runs yet",
    proof_both: "Checked by tests and by a critic of another vendor",
    proof_tests: "Checked by tests; no review",
    proof_review: "Reviewed by a critic of another vendor; no test backs it",
    unseen: "Not reviewed, the critic saw only line counts: {names}",
    proof_changed: "The tests pass only as this run changed them; the original ones do not",
    merge_changed: "This result passes only the tests that the run itself changed.\nRead these edits first. Merge {branch} anyway?",
    proof_none: "Nothing checked this result: no test ran and no critic reviewed it",
    merge_unproven: "Nothing checked this result, or there is no record of it.\nRead the diff first. Merge {branch} anyway?",
    merge_anyway: "Merge unchecked work",
    no_pools: "No providers enabled", unknown: "unknown", resets: "resets in {t}",
    as_of: "cached", steps: "Steps", log: "Log", run: "Run", truncated: "Diff is cut; see all with: {cmd}",
    need_text: "Write the task or question first.", need_project: "Choose a project folder first.",
    confirm_edit: "Let the agent edit files?", confirm_verify: "Run the checks (agent-written code)?",
    confirm_commit: "Commit the result to the run's branch?",
    confirm_risky: "Risky change: go on anyway?", go_anyway: "Go on anyway", tried: "via {who}",
    status_running: "running", status_done: "done", status_failed: "failed",
    status_cancelled: "cancelled", status_error: "error", paid: "paid credits possible",
    cancel_word: "Cancel",
  },
  ru: {
    no_project: "Папка проекта не выбрана", choose_folder: "Выбрать папку…", task_label: "Задача или вопрос",
    ask: "Спросить", council: "Совет", review: "Ревью", fix: "Починить", feature: "Сделать фичу",
    opt_confirm: "Спрашивать перед правкой, проверкой и коммитом", opt_plan: "Сначала одобрить план",
    hint_kinds: "«Спросить», «Совет» и «Ревью» только читают проект. «Починить» и «Сделать фичу» работают в отдельном git worktree и ветке; ваша копия меняется только после слияния.",
    limits: "Лимиты", history: "История", refresh: "Обновить", loading: "Загрузка…", close: "Закрыть",
    cancel: "Остановить", stopping: "Останавливаю…", yes: "Разрешить", no: "Запретить", approve: "Одобрить",
    revise: "Переделать", cancel_run: "Отменить запуск", revise_note: "Что изменить в плане?",
    plan_title: "План на проверку", plan_steps: "Шаги", plan_tests: "Тесты", plan_risks: "Риски",
    diff: "Diff", merge: "Влить ветку", merge_q: "Влить {branch} в {into}?\nПапка: {repo}\nНичего не отправляется (push не делается).",
    merge_dirty: "В проекте есть незакоммиченные изменения: сначала закоммитьте или уберите их в stash.",
    merged: "Влито: коммит {commit}", branch: "Ветка", commit: "Коммит", notes: "Заметки",
    findings: "Замечания", answer: "Ответ", synthesis: "Итог", agreements: "Согласны",
    disagreements: "Расходятся", risks: "Риски", recommendation: "Рекомендация",
    checks_failed: "Проверки не прошли", checks_none: "Ни один тест не запускался", no_runs: "Запусков пока нет",
    proof_both: "Проверено тестами и критиком другого вендора",
    proof_tests: "Проверено тестами, ревью не было",
    proof_review: "Проверено критиком другого вендора, но не тестами",
    unseen: "Не проверено, критик видел только число строк: {names}",
    proof_changed: "Тесты проходят только в изменённом виде, исходные не проходят",
    merge_changed: "Этот результат проходит только те тесты, которые изменил сам запуск.\nСначала прочитайте эти правки. Всё равно влить {branch}?",
    proof_none: "Результат никто не проверил: тесты не запускались, ревью не было",
    merge_unproven: "Этот результат никто не проверил, или записи о проверке нет.\nСначала прочитайте diff. Всё равно влить {branch}?",
    merge_anyway: "Влить непроверенное",
    no_pools: "Нет включённых провайдеров", unknown: "неизвестно", resets: "сброс через {t}",
    as_of: "из кэша", steps: "Шаги", log: "Журнал", run: "Запуск", truncated: "Diff обрезан; весь: {cmd}",
    need_text: "Сначала напишите задачу или вопрос.", need_project: "Сначала выберите папку проекта.",
    confirm_edit: "Разрешить агенту править файлы?", confirm_verify: "Запустить проверки (код написан агентом)?",
    confirm_commit: "Закоммитить результат в ветку запуска?",
    confirm_risky: "Рискованное изменение: всё равно продолжить?", go_anyway: "Всё равно продолжить", tried: "через {who}",
    status_running: "идёт", status_done: "готово", status_failed: "не удалось",
    status_cancelled: "отменено", status_error: "ошибка", paid: "возможны платные кредиты",
    cancel_word: "Отмена",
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

// ------------------------------------------------------------------ project
const state = { cursor: 0, ops: new Map(), project: null, polling: false };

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
    box.append(el("div", { class: "run", title: run.task, onclick: () => openRun(run.id) },
      el("span", { class: "muted", text: "#" + run.id }),
      el("div", {},
        el("div", { class: "run-task", text: run.task || run.mode }),
        el("div", { class: "run-meta", text: run.mode + " · " + run.created + (run.cost ? " · " + run.cost : "") })),
      el("span", { class: "badge " + run.status, text: run.status })));
  }
}

// --------------------------------------------------------------- operations
function statusText(status) { return t("status_" + status) === "status_" + status ? status : t("status_" + status); }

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
  const steps = el("div", { class: "steps" });
  const log = el("pre", { class: "log" });
  const questions = el("div");
  const result = el("div", { class: "result" });
  node.append(el("div", { class: "op-head" },
    el("span", { class: "badge", text: t(op.kind) }),
    el("span", { class: "op-title", text: op.title }), badge, stop), steps, questions, log, result);
  byId("ops").prepend(node);
  card = { node, badge, stop, steps, log, questions, result, stepNodes: new Map(), lines: 0, status: null };
  state.ops.set(op.id, card);
  return card;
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
    case "run": addLine(card, "▶ " + t("run") + " #" + event.run + " (" + event.mode + ")"); break;
    case "step": {
      const key = event.run + ":" + event.index;
      let chip = card.stepNodes.get(key);
      if (!chip) {
        chip = el("span", { class: "step" });
        card.stepNodes.set(key, chip);
        card.steps.append(chip);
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

function updateOp(op) {
  const card = opCard(op);
  if (card.status === op.status) return;
  card.status = op.status;
  card.node.className = "panel op " + op.status;
  card.badge.className = "badge " + op.status;
  card.badge.textContent = statusText(op.status);
  if (op.status !== "running") {
    card.stop.classList.add("hidden");
    clear(card.questions);
    showResult(card.result, op);
    refreshHistory();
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
function proofView(proof) {
  if (!Object.hasOwn(PROOFS, proof)) return null;
  const [mark, key] = PROOFS[proof];
  return el("div", { class: "proof " + (mark === "✓ " ? "tested" : "untested"), text: mark + t(key) });
}

function runActions(runId, branch, commit, merged) {
  if (!branch || !runId) return null;
  const row = el("div", { class: "row-actions" });
  row.append(el("button", { type: "button", text: t("diff"), onclick: () => showDiff(runId) }));
  if (commit && !merged) {
    row.append(el("button", { type: "button", class: "primary", text: t("merge"), onclick: () => mergeRun(runId) }));
  }
  return row;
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
    const actions = runActions(r.run_id, r.branch, r.commit, false);
    if (actions) box.append(actions);
  }
}

// ---------------------------------------------------------------- questions
function questionCard(q) {
  const box = el("div", { class: "question" });
  const send = async (answer, note) => {
    for (const b of box.querySelectorAll("button")) b.disabled = true;
    const result = await call("answer", q.id, answer, note || "");
    if (!result.ok) for (const b of box.querySelectorAll("button")) b.disabled = false;
  };
  if (q.kind === "confirm") {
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
    const owner = operations.find((op) => op.status === "running" && op.runs.includes(q.run));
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
  if (run.branch) body.append(el("div", { class: "muted", text: t("branch") + ": " + run.branch + (run.commit ? " · " + t("commit") + ": " + run.commit : "") + (run.merged ? " · " + run.merged : "") }));
  const proof = proofView(run.proof);
  if (proof) body.append(proof);
  const actions = runActions(run.id, run.branch, run.commit && run.status === "done" ? run.commit : null, run.merged);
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

async function mergeRun(runId) {
  const check = await call("merge_check", runId);
  if (!check.ok) return;
  if (!check.clean) { toast(t("merge_dirty")); return; }
  // the person agrees to this exact target; Python refuses if HEAD moved since
  if (!(await ask(t("merge_q", { branch: check.branch, into: check.into, repo: check.repo }), t("merge")))) return;
  const doubt = check.proof === "tests-changed" ? "merge_changed" : "merge_unproven";
  if (check.unproven && !(await ask(t(doubt, { branch: check.branch }), t("merge_anyway")))) return;
  const result = await call("merge", runId, check.into, check.head, check.unproven);
  if (result.ok) {
    toast(t("merged", { commit: result.commit }), "info");
    refreshHistory();
    closeDrawer();
  }
}

// -------------------------------------------------------------------- setup
function applyI18n() {
  document.documentElement.lang = lang;
  for (const node of document.querySelectorAll("[data-i18n]")) node.textContent = t(node.dataset.i18n);
  byId("task").placeholder = t("task_label");
  showProject(state.project);
}

function wire() {
  for (const button of document.querySelectorAll(".action")) {
    button.addEventListener("click", () => start(button.dataset.kind));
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
