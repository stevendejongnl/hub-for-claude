"use strict";

// The Workflows tab: the workflow runs of every running Claude Code session, from GET /api/workflows.
// Loaded after app.js. It polls only while its view is shown. Every animation comes from a change
// between two polls: a new tool call, an agent that starts, or an agent that finishes.

const WORKFLOW_POLL_MS = 2000;
const WORKFLOW_STORAGE_KEY = "hub-for-claude-workflows";
const TERMINAL_LINE_COUNT = 3;
const COUNTER_ANIMATION_MS = 600;
const FEED_LIMIT = 9;
const RUN_LOG_LIMIT = 50;
const SPARK_BUCKETS = 34;
const SPARK_BUCKET_MS = 30000;
const SPARK_WIDTH = 120;
const SPARK_HEIGHT = 40;
const SPARK_STEP = SPARK_WIDTH / (SPARK_BUCKETS - 2);
const SPARK_SCALE_MINIMUM = 4;
const SPARK_BOX_HEIGHT = 44;
const DAG_COLUMN_MIN = 190;
const DAG_COLUMN_GAP = 40;
const ORBIT_WIDTH = 640;
const ORBIT_HEIGHT = 460;
const ORBIT_OUTER_RADIUS = 175;
const ORBIT_INNER_RADIUS = 95;
const HUB_RADIUS = 30;
const POPOVER_WIDTH = 260;
const POPOVER_HEIGHT = 118;
const EDGE_TOLERANCE_PX = 1;
const SVG_NAMESPACE = "http://www.w3.org/2000/svg";
const REDUCED_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)");
const TERMINAL_TRANSITIONS = ["is-updated", "is-started", "is-finished"];
const AGENT_STATE_NAMES = { pending: "Waiting", queued: "Queued", running: "Running", limited: "Usage limit", done: "Done", failed: "Failed" };
const TERMINAL_STATUS_TEXT = { pending: "waiting", queued: "queued", running: "running", limited: "limit", done: "exit 0", failed: "exit 1" };
const RESULT_PLACEHOLDERS = { pending: "Not started yet.", queued: "Waiting for a free slot.", running: "Still working.", limited: "Stopped at the usage limit.", done: "", failed: "" };
const SPAN_OPTIONS = [60, 90, 120, 180, 240, 300, 420, 600, 900, 1200, 1800];
const AXIS_STEPS = [10, 15, 30, 60, 120, 300, 600, 900, 1200, 1800, 3600];

const workflows = {
  generation: 0,
  active: false,
  timer: null,
  snapshot: null,
  baseline: true,
  agentMemory: new Map(),
  runMemory: new Map(),
  selected: new Set(),
  userChose: false,
  accountFilter: "all",
  hideIdle: false,
  focusRunId: null,
  view: "columns",
  follow: false,
  newestFirst: false,
  followedKey: null,
  agentId: null,
  hoverAgentId: null,
  builtKey: "",
  switcherKey: null,
  cardOrderKey: "",
  filterKey: "",
  counters: new Map(),
  counterFrameRequested: false,
  feedRunId: null,
  feedSeen: new Set(),
};
const workflowCards = new Map();
const runGraph = { runId: null, root: null, svg: null, nodes: new Map(), heads: new Map(), edges: [] };
const orbitView = {
  root: null, svg: null, nodes: new Map(), labels: new Map(), edges: [], positions: new Map(),
  arc: null, arcLength: 0, hubText: null, phases: new Map(), popover: null,
};
const ganttView = { axis: null, gridlines: null, nowLine: null, bars: new Map(), phaseBands: new Map() };
const workflowParts = { detail: null, header: null };

/* ---------- formatting ---------- */

function formatTokens(value) {
  const number = Number(value) || 0;
  if (number < 1000) return String(number);
  if (number < 100000) return `${(number / 1000).toFixed(1)}k`;
  if (number < 1000000) return `${Math.round(number / 1000)}k`;
  return `${(number / 1000000).toFixed(2)}M`;
}

function formatClock(seconds) {
  const safe = Math.max(0, Math.round(seconds));
  const hours = Math.floor(safe / 3600);
  const minutes = Math.floor((safe % 3600) / 60);
  const rest = String(safe % 60).padStart(2, "0");
  if (hours > 0) return `${hours}:${String(minutes).padStart(2, "0")}:${rest}`;
  return `${minutes}:${rest}`;
}

function formatMilliseconds(milliseconds) {
  return formatClock(milliseconds / 1000);
}

function formatModel(model) {
  return (model || "unknown").replace("claude-", "");
}

function formatSpanShort(milliseconds) {
  const minutes = Math.floor(Math.max(0, milliseconds) / 60000);
  if (minutes < 60) return `${minutes}m`;
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}

function formatAgo(milliseconds) {
  const minutes = Math.round(Math.max(0, milliseconds) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 60 * 24) return `${Math.round(minutes / 60)} h ago`;
  return `${Math.round(minutes / 60 / 24)} d ago`;
}

function capitalize(text) {
  const value = String(text || "");
  return value.charAt(0).toUpperCase() + value.slice(1);
}

function pluralize(count, word) {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

function withFullStop(text) {
  const value = String(text || "").trim();
  if (!value) return "";
  return /[.!?]$/.test(value) ? value : `${value}.`;
}

/* ---------- DOM helpers ---------- */

function makeSvg(tag, attributes) {
  const node = document.createElementNS(SVG_NAMESPACE, tag);
  for (const name of Object.keys(attributes || {})) node.setAttribute(name, attributes[name]);
  return node;
}

function makeField(tag, className, fieldName) {
  const node = makeElement(tag, className);
  node.dataset.field = fieldName;
  return node;
}

function makeStat(label, fieldName) {
  const wrapper = makeElement("div");
  wrapper.append(makeElement("dt", null, label), makeField("dd", null, fieldName));
  return wrapper;
}

function setText(node, text) {
  if (node && node.textContent !== text) node.textContent = text;
}

function setField(root, fieldName, text) {
  const node = root.querySelector(`[data-field="${fieldName}"]`);
  setText(node, text);
  return node;
}

function setNumber(node, value) {
  const text = String(value);
  if (node.textContent === text) return;
  const isFirstRender = node.textContent === "";
  node.textContent = text;
  if (!isFirstRender) restartAnimation(node, "bump");
}

function restartAnimation(node, className) {
  if (!node || REDUCED_MOTION.matches) return;
  node.classList.remove(className);
  node.getBoundingClientRect();
  node.classList.add(className);
}

function makeCheckMark() {
  const svg = makeSvg("svg", { viewBox: "0 0 10 10", "aria-hidden": "true" });
  svg.appendChild(makeSvg("path", { d: "M1.5 5.2 L4 7.5 L8.5 2.5" }));
  return svg;
}

function makeStateGlyph() {
  const svg = makeSvg("svg", { class: "mark-svg glyph", viewBox: "0 0 24 24", "aria-hidden": "true" });
  svg.style.setProperty("--ring-length", "56.55");
  svg.appendChild(makeSvg("circle", { class: "mark-track", cx: "12", cy: "12", r: "9", "stroke-width": "2" }));
  svg.appendChild(makeSvg("circle", { class: "mark-arc", cx: "12", cy: "12", r: "9", "stroke-width": "2.5" }));
  const check = makeSvg("path", { class: "mark-check", d: "M8 12.3 L10.8 15 L16 9.3", "stroke-width": "2.4" });
  check.style.setProperty("--mark-length", "12");
  const cross = makeSvg("path", { class: "mark-cross", d: "M9.2 9.2 L14.8 14.8 M14.8 9.2 L9.2 14.8", "stroke-width": "2.4" });
  cross.style.setProperty("--mark-length", "16");
  svg.append(check, cross);
  return svg;
}

function isWorkflowsShown() {
  return !element("workflows-view").hidden;
}

/* ---------- saved choices ---------- */

function readWorkflowChoices() {
  try {
    const saved = JSON.parse(localStorage.getItem(WORKFLOW_STORAGE_KEY) || "null");
    return saved && typeof saved === "object" ? saved : null;
  } catch (problem) {
    return null;
  }
}

function restoreWorkflowChoices() {
  const saved = readWorkflowChoices();
  if (!saved) return;
  if (Array.isArray(saved.selected) && saved.userChose) {
    workflows.selected = new Set(saved.selected.filter((key) => typeof key === "string"));
    workflows.userChose = true;
  }
  if (typeof saved.focusRunId === "string") workflows.focusRunId = saved.focusRunId;
  if (saved.view === "orbit") workflows.view = "orbit";
  workflows.follow = saved.follow === true;
  workflows.newestFirst = saved.newestFirst === true;
}

function saveWorkflowChoices() {
  const choices = {
    userChose: workflows.userChose,
    selected: [...workflows.selected],
    focusRunId: workflows.focusRunId,
    view: workflows.view,
    follow: workflows.follow,
    newestFirst: workflows.newestFirst,
  };
  try {
    localStorage.setItem(WORKFLOW_STORAGE_KEY, JSON.stringify(choices));
  } catch (problem) {
    console.warn("Hub for Claude could not save the Workflows choices:", problem.message);
  }
}

/* ---------- data lookups ---------- */

function sessionKey(session) {
  return `${session.account}/${session.sessionId}`;
}

function runsOfSession(session) {
  const runs = [];
  for (const runId of session.runIds || []) {
    const run = workflows.snapshot.runs[runId];
    if (run) runs.push(run);
  }
  return runs;
}

function sessionOfRun(run) {
  for (const session of workflows.snapshot.sessions) {
    if (session.sessionId === run.sessionId && session.account === run.account) return session;
  }
  return null;
}

function isLiveRun(run) {
  return run.status === "running";
}

function agentKey(agent) {
  return agent.agentId || `#${agent.index}`;
}

function findAgent(run, key) {
  for (const agent of run.agents) {
    if (agentKey(agent) === key) return agent;
  }
  return null;
}

function agentsInPhase(run, phaseIndex) {
  return run.agents.filter((agent) => agent.phaseIndex === phaseIndex);
}

function hasItemName(agent) {
  return agent.label.includes(":");
}

function itemName(agent) {
  return agent.label.split(":")[1] || agent.label;
}

function laneItems(run) {
  return [...new Set(agentsInPhase(run, 1).map(itemName))];
}

function isFinishedAgent(agent) {
  return agent.state === "done" || agent.state === "failed";
}

function countFinished(agents) {
  return agents.filter(isFinishedAgent).length;
}

// The run file names no dependencies, so an agent follows the same item in the phase before it.
function findDependency(run, agent) {
  if (agent.phaseIndex <= 1 || !hasItemName(agent)) return null;
  for (const other of run.agents) {
    if (other.phaseIndex === agent.phaseIndex - 1 && hasItemName(other) && itemName(other) === itemName(agent)) return other;
  }
  return null;
}

function edgeSources(run, agent) {
  if (agent.phaseIndex <= 1) return [];
  const dependency = findDependency(run, agent);
  if (dependency) return [dependency];
  return agentsInPhase(run, agent.phaseIndex - 1);
}

function isLimited(agent) {
  return agent.state === "running" && Boolean(agent.limit);
}

function limitedAgent(run) {
  return run.agents.find(isLimited) || null;
}

function displayState(agent) {
  if (isLimited(agent)) return "limited";
  if (agent.state === "pending" && agent.queuedAt !== null && agent.queuedAt !== undefined) return "queued";
  return agent.state;
}

function earliestTime(run) {
  const times = run.agents.map((agent) => agent.queuedAt || agent.startedAt).filter(Boolean);
  return times.length ? Math.min(...times) : null;
}

function runStartMs(run) {
  return run.startTime || earliestTime(run) || Date.now();
}

function latestEnd(run) {
  const ends = run.agents.map((agent) => agent.endedAt).filter(Boolean);
  return ends.length ? Math.max(...ends) : null;
}

function runNowMs(run) {
  const start = runStartMs(run);
  if (isLiveRun(run)) return Math.max(start, Date.now());
  if (run.startTime && run.durationMs !== null && run.durationMs !== undefined) return run.startTime + run.durationMs;
  return Math.max(start, latestEnd(run) || start);
}

function agentEndMs(agent, now) {
  if (agent.endedAt) return agent.endedAt;
  if (isLimited(agent) && agent.limit.at) return agent.limit.at;
  return agent.state === "running" ? now : agent.startedAt;
}

function agentRunningMs(agent, now) {
  if (!agent.startedAt) return 0;
  return Math.max(0, agentEndMs(agent, now) - agent.startedAt);
}

function agentQueuedMs(agent, now) {
  if (agent.queuedAt === null || agent.queuedAt === undefined) return 0;
  return Math.max(0, (agent.startedAt || now) - agent.queuedAt);
}

function activePhaseTitles(run) {
  const titles = [];
  for (const agent of run.agents) {
    if (agent.state === "running" && !titles.includes(agent.phaseTitle)) titles.push(agent.phaseTitle);
  }
  return titles;
}

function phaseTextForRun(run) {
  if (!isLiveRun(run)) return run.status || "finished";
  if (limitedAgent(run)) return "paused at the usage limit";
  const titles = activePhaseTitles(run).filter(Boolean);
  return titles.length ? titles.join(" + ") : "starting";
}

function summarizeSession(session) {
  const runs = runsOfSession(session);
  const live = runs.filter(isLiveRun);
  const summary = { runs, liveCount: live.length, finishedCount: runs.length - live.length, activeRun: live[0] || runs[0] || null };
  const agents = summary.activeRun ? summary.activeRun.agents : [];
  summary.totalAgents = agents.length;
  summary.finishedAgents = countFinished(agents);
  summary.runningAgents = runs.reduce((total, run) => total + run.agents.filter((agent) => agent.state === "running").length, 0);
  summary.isBusy = live.length > 0 || session.status === "busy";
  return summary;
}

function toolKey(tool) {
  return `${tool.at}|${tool.name}|${tool.summary}`;
}

/* ---------- normalizing the snapshot ---------- */

function otherPhaseIndex(run) {
  const index = run.phases.findIndex((phase) => phase.isOther);
  if (index >= 0) return index + 1;
  run.phases.push({ title: "Other", detail: "agents without a known phase", isOther: true });
  return run.phases.length;
}

function normalizeAgent(run, agent) {
  agent.label = String(agent.label || agent.agentId || `agent ${agent.index}`);
  agent.tools = Array.isArray(agent.tools) ? agent.tools : [];
  agent.tokens = Number(agent.tokens) || 0;
  agent.toolCalls = Number(agent.toolCalls) || 0;
  if (!AGENT_STATE_NAMES[agent.state]) agent.state = "pending";
  if (agent.phaseIndex >= 1 && agent.phaseIndex <= run.phases.length) return;
  agent.phaseIndex = otherPhaseIndex(run);
}

function normalizeRun(run) {
  run.phases = Array.isArray(run.phases) ? run.phases.map((phase) => ({ title: phase.title || "", detail: phase.detail || "" })) : [];
  run.agents = Array.isArray(run.agents) ? run.agents : [];
  run.logs = Array.isArray(run.logs) ? run.logs : [];
  for (const agent of run.agents) normalizeAgent(run, agent);
}

function normalizeSnapshot(snapshot) {
  snapshot.sessions = Array.isArray(snapshot.sessions) ? snapshot.sessions : [];
  snapshot.runs = snapshot.runs && typeof snapshot.runs === "object" ? snapshot.runs : {};
  snapshot.problems = Array.isArray(snapshot.problems) ? snapshot.problems : [];
  for (const run of Object.values(snapshot.runs)) normalizeRun(run);
  return snapshot;
}

/* ---------- changes between two polls ---------- */

function lastToolAt(agent) {
  return agent.tools.length ? agent.tools[agent.tools.length - 1].at || 0 : 0;
}

function agentChanges(run, agent, before) {
  const base = { runId: run.runId, agentKey: agentKey(agent) };
  if (!before) return agent.state === "running" ? [{ ...base, type: "start" }] : [];
  const changes = [];
  if (before.state !== "running" && agent.state === "running") changes.push({ ...base, type: "start" });
  if (agent.toolCalls > before.toolCalls || lastToolAt(agent) > before.lastAt) changes.push({ ...base, type: "tool" });
  if (before.state !== agent.state && isFinishedAgent(agent)) changes.push({ ...base, type: agent.state });
  return changes;
}

function collectChanges(snapshot) {
  const changes = [];
  const agentMemory = new Map();
  const runMemory = new Map();
  for (const run of Object.values(snapshot.runs)) {
    runMemory.set(run.runId, run.status);
    if (workflows.runMemory.get(run.runId) === "running" && !isLiveRun(run)) changes.push({ runId: run.runId, agentKey: null, type: "finished" });
    for (const agent of run.agents) {
      const key = `${run.runId}/${agentKey(agent)}`;
      changes.push(...agentChanges(run, agent, workflows.agentMemory.get(key)));
      agentMemory.set(key, { state: agent.state, toolCalls: agent.toolCalls, lastAt: lastToolAt(agent) });
    }
  }
  const isBaseline = workflows.baseline;
  workflows.agentMemory = agentMemory;
  workflows.runMemory = runMemory;
  workflows.baseline = false;
  return isBaseline ? [] : changes;
}

/* ---------- polling ---------- */

function syncWorkflowPolling() {
  if (isWorkflowsShown()) startWorkflowPolling();
  else stopWorkflowPolling();
}

function startWorkflowPolling() {
  if (workflows.active) return;
  workflows.active = true;
  workflows.generation += 1;
  workflows.baseline = true;
  workflows.builtKey = "";
  pollWorkflows(workflows.generation);
}

function stopWorkflowPolling() {
  if (!workflows.active) return;
  workflows.active = false;
  workflows.generation += 1;
  clearTimeout(workflows.timer);
  hidePopover();
}

async function pollWorkflows(generation) {
  if (generation !== workflows.generation) return;
  if (!document.hidden) await fetchWorkflows(generation);
  if (generation !== workflows.generation) return;
  workflows.timer = setTimeout(pollWorkflows, WORKFLOW_POLL_MS, generation);
}

async function fetchWorkflows(generation) {
  try {
    const snapshot = await api("/api/workflows");
    if (generation !== workflows.generation) return;
    showFetchProblem("");
    receiveSnapshot(normalizeSnapshot(snapshot));
  } catch (problem) {
    showFetchProblem(`Hub for Claude could not read the workflow runs: ${problem.message}`);
  }
}

function showFetchProblem(text) {
  const line = element("wf-fetch-problem");
  line.hidden = !text;
  setText(line, text);
}

function receiveSnapshot(snapshot) {
  const changes = collectChanges(snapshot);
  workflows.snapshot = snapshot;
  applyDefaultSelection(snapshot.sessions);
  renderWorkflows(changes);
}

/* ---------- selection ---------- */

function hasLiveRun(session) {
  return runsOfSession(session).some(isLiveRun);
}

function selectionIsGone(sessions) {
  if (workflows.selected.size === 0) return false;
  return !sessions.some((session) => workflows.selected.has(sessionKey(session)));
}

// Until the user picks sessions, every session with a running run is selected.
function applyDefaultSelection(sessions) {
  if (workflows.userChose && !selectionIsGone(sessions)) return;
  workflows.userChose = false;
  workflows.selected = new Set(sessions.filter(hasLiveRun).map(sessionKey));
}

function chooseSelection(selected) {
  workflows.selected = selected;
  workflows.userChose = true;
  saveWorkflowChoices();
  renderWorkflows([]);
}

/* ---------- the whole view ---------- */

function renderProblems(problems) {
  const bar = element("wf-problems");
  bar.hidden = problems.length === 0;
  const key = JSON.stringify(problems);
  if (bar.dataset.key === key) return;
  bar.dataset.key = key;
  element("wf-problem-list").replaceChildren(...problems.map((text) => makeElement("li", null, String(text))));
}

function renderWorkflows(changes) {
  const snapshot = workflows.snapshot;
  if (!snapshot) return;
  renderProblems(snapshot.problems);
  const hasSessions = snapshot.sessions.length > 0;
  element("wf-empty").hidden = hasSessions;
  setText(element("wf-empty"), "No Claude Code session is running.");
  element("wf-sessions").hidden = !hasSessions;
  element("wf-run-panel").hidden = !hasSessions;
  if (!hasSessions) return closeAgentDrawer();
  renderWorkflowAccountFilter(snapshot.sessions);
  syncSessionCards(snapshot.sessions);
  updateSessionCards();
  playCardChanges(changes);
  const runIds = selectedRunIds();
  syncFocus(runIds);
  syncSwitcher(runIds);
  updateSwitcher();
  updateRunEmpty(runIds);
  element("wf-run-body").hidden = workflows.focusRunId === null;
  if (workflows.focusRunId !== null) renderFocusedRun(changes);
  if (isIdeOpen()) renderIde();
}

/* ---------- session cards ---------- */

function workflowAccounts(sessions) {
  return unique(sessions.map((session) => session.account));
}

function renderWorkflowAccountFilter(sessions) {
  const accounts = workflowAccounts(sessions);
  if (workflows.accountFilter !== "all" && !accounts.includes(workflows.accountFilter)) workflows.accountFilter = "all";
  const key = `${accounts.join(",")}|${workflows.accountFilter}`;
  if (workflows.filterKey === key) return;
  workflows.filterKey = key;
  const buttons = ["all", ...accounts].map(makeAccountFilterButton);
  element("wf-account-filter").replaceChildren(...buttons);
}

function makeAccountFilterButton(account) {
  const button = makeElement("button", null, account === "all" ? "All" : capitalize(account));
  button.type = "button";
  button.dataset.account = account;
  button.setAttribute("aria-selected", String(account === workflows.accountFilter));
  return button;
}

function syncSessionCards(sessions) {
  const keys = sessions.map(sessionKey);
  const orderKey = keys.join(",");
  if (workflows.cardOrderKey === orderKey) return;
  workflows.cardOrderKey = orderKey;
  for (const [key, refs] of workflowCards) {
    if (!keys.includes(key)) {
      refs.card.remove();
      workflowCards.delete(key);
    }
  }
  const cards = sessions.map((session) => (workflowCards.get(sessionKey(session)) || createSessionCard(session)).card);
  element("wf-card-grid").replaceChildren(...cards);
}

function makeCardStat(term, className) {
  const item = makeElement("span", "c-stats-item");
  const value = makeElement("span", `c-stats-value ${className}`);
  item.append(makeElement("span", "c-stats-term", term), value);
  return { item, value };
}

function makeSparkline(account) {
  const svg = makeSvg("svg", {
    class: `c-spark ${accountClass(account)}`, viewBox: `0 0 ${SPARK_WIDTH} ${SPARK_HEIGHT}`,
    preserveAspectRatio: "none", "aria-hidden": "true",
  });
  const track = makeSvg("g", { class: "spark-track" });
  const area = makeSvg("path", { class: "area" });
  const line = makeSvg("path", { class: "line" });
  track.append(area, line);
  svg.appendChild(track);
  return { svg, area, line };
}

function makeCardTop(session) {
  const top = makeElement("span", "c-top");
  const check = makeElement("span", "check");
  check.appendChild(makeCheckMark());
  const status = makeElement("span", "c-status");
  const pulse = makeElement("span", "pulse");
  const statusText = makeElement("span", "c-status-text");
  status.append(pulse, statusText);
  top.append(check, chip(capitalize(session.account), accountClass(session.account)), makeElement("span"), status);
  return { top, pulse, statusText };
}

function createSessionCard(session) {
  const card = makeElement("button", "c-card");
  card.type = "button";
  card.dataset.session = sessionKey(session);
  card.setAttribute("aria-pressed", "false");
  const top = makeCardTop(session);
  const spark = makeSparkline(session.account);
  const wrap = makeElement("span", "c-spark-wrap");
  const end = makeElement("span", "c-spark-end");
  const endDot = makeElement("span", `c-end-dot ${accountClass(session.account)}`);
  end.appendChild(endDot);
  wrap.append(spark.svg, end);
  const stats = makeElement("span", "c-stats");
  const live = makeCardStat("Live", "number");
  const done = makeCardStat("Done", "number");
  const agents = makeCardStat("Agents", "number");
  const age = makeCardStat("Age", "c-age");
  stats.append(live.item, done.item, agents.item, age.item);
  const refs = {
    card, pulse: top.pulse, statusText: top.statusText, name: makeElement("span", "c-name"), project: makeElement("span", "c-project"),
    area: spark.area, line: spark.line, endDot, phase: makeElement("span", "c-phase"),
    live: live.value, done: done.value, agents: agents.value, age: age.value,
  };
  card.append(top.top, refs.name, refs.project, wrap, refs.phase, stats);
  workflowCards.set(sessionKey(session), refs);
  return refs;
}

function searchQuery() {
  return element("search").value.trim().toLowerCase();
}

function matchesWorkflowSearch(session, summary) {
  const query = searchQuery();
  if (!query) return true;
  const words = [session.name, session.project, session.cwd, ...summary.runs.map((run) => run.workflowName)];
  return words.join(" ").toLowerCase().includes(query);
}

function isCardVisible(session, summary) {
  if (workflows.accountFilter !== "all" && session.account !== workflows.accountFilter) return false;
  if (workflows.hideIdle && !summary.isBusy) return false;
  return matchesWorkflowSearch(session, summary);
}

function updateSessionCards() {
  if (!workflows.snapshot) return;
  for (const session of workflows.snapshot.sessions) {
    const refs = workflowCards.get(sessionKey(session));
    if (refs) updateSessionCard(session, refs, summarizeSession(session));
  }
  const count = workflows.selected.size;
  const runCount = selectedRunIds().length;
  setText(element("wf-selected-count"), count ? `${pluralize(count, "session")}, ${pluralize(runCount, "run")}` : "Nothing selected");
  const watch = element("wf-watch");
  setText(watch, runCount ? `Watch ${runCount}` : "Watch");
  watch.disabled = runCount === 0;
  element("wf-hide-idle").setAttribute("aria-pressed", String(workflows.hideIdle));
}

function updateCardPhase(phase, summary) {
  const run = summary.activeRun;
  const key = run ? `${run.workflowName}|${phaseTextForRun(run)}|${summary.finishedAgents}/${summary.totalAgents}` : "none";
  if (phase.dataset.key === key) return;
  phase.dataset.key = key;
  if (!run) return phase.replaceChildren(document.createTextNode("No workflow runs yet"));
  const text = `  ${phaseTextForRun(run)}, ${summary.finishedAgents}/${summary.totalAgents}`;
  phase.replaceChildren(makeElement("b", null, run.workflowName), document.createTextNode(text));
}

function updateSessionCard(session, refs, summary) {
  refs.card.setAttribute("aria-pressed", String(workflows.selected.has(sessionKey(session))));
  refs.card.hidden = !isCardVisible(session, summary);
  if (refs.card.title !== (session.cwd || "")) refs.card.title = session.cwd || "";
  refs.pulse.classList.toggle("live", summary.isBusy);
  setText(refs.statusText, session.status || (summary.isBusy ? "busy" : "idle"));
  setText(refs.name, session.name || session.sessionId);
  setText(refs.project, session.project || session.cwd || "");
  updateCardPhase(refs.phase, summary);
  setNumber(refs.live, summary.liveCount);
  setNumber(refs.done, summary.finishedCount);
  setNumber(refs.agents, summary.runningAgents);
  setText(refs.age, session.startedAt ? formatSpanShort(Date.now() - session.startedAt) : "");
  updateSparkline(refs, sessionActivity(summary.runs));
}

/* ---------- sparkline: running agents and tool calls per 30 seconds ---------- */

function sparkFirstBucket(now) {
  return Math.floor(now / SPARK_BUCKET_MS) - SPARK_BUCKETS + 1;
}

function addToolCounts(counts, agent, first) {
  for (const tool of agent.tools) {
    const bucket = Math.floor((tool.at || 0) / SPARK_BUCKET_MS) - first;
    if (bucket >= 0 && bucket < SPARK_BUCKETS) counts[bucket] += 1;
  }
}

function addRunningCounts(counts, agent, first, now) {
  if (!agent.startedAt) return;
  const from = Math.max(0, Math.floor(agent.startedAt / SPARK_BUCKET_MS) - first);
  const to = Math.min(SPARK_BUCKETS - 1, Math.floor(agentEndMs(agent, now) / SPARK_BUCKET_MS) - first);
  for (let bucket = from; bucket <= to; bucket += 1) counts[bucket] += 1;
}

function sessionActivity(runs) {
  const now = Date.now();
  const first = sparkFirstBucket(now);
  const counts = new Array(SPARK_BUCKETS).fill(0);
  for (const run of runs) {
    for (const agent of run.agents) {
      addToolCounts(counts, agent, first);
      addRunningCounts(counts, agent, first, isLiveRun(run) ? now : runNowMs(run));
    }
  }
  return { counts, first, now };
}

function sparkY(value, scale) {
  return SPARK_HEIGHT - 3 - (value / scale) * (SPARK_HEIGHT - 8);
}

// Each point sits at the middle of its 30 seconds, so the line moves left a little at every poll.
function sparkX(bucket, activity) {
  const middle = (activity.first + bucket + 0.5) * SPARK_BUCKET_MS;
  return SPARK_WIDTH - ((activity.now - middle) / SPARK_BUCKET_MS) * SPARK_STEP;
}

function sparkLinePath(activity, scale) {
  return activity.counts
    .map((value, bucket) => `${bucket === 0 ? "M" : "L"}${sparkX(bucket, activity).toFixed(2)} ${sparkY(value, scale).toFixed(2)}`)
    .join(" ");
}

function updateSparkline(refs, activity) {
  const scale = Math.max(SPARK_SCALE_MINIMUM, ...activity.counts);
  const linePath = sparkLinePath(activity, scale);
  if (refs.line.getAttribute("d") === linePath) return;
  const firstX = sparkX(0, activity).toFixed(2);
  const lastX = sparkX(SPARK_BUCKETS - 1, activity).toFixed(2);
  refs.line.setAttribute("d", linePath);
  refs.area.setAttribute("d", `${linePath} L${lastX} ${SPARK_HEIGHT} L${firstX} ${SPARK_HEIGHT} Z`);
  const lastValue = activity.counts[SPARK_BUCKETS - 1];
  const top = SPARK_BOX_HEIGHT - (sparkY(lastValue, scale) / SPARK_HEIGHT) * SPARK_BOX_HEIGHT;
  refs.endDot.style.top = `-${top.toFixed(1)}px`;
  refs.endDot.style.opacity = lastValue > 0 ? "1" : "0.5";
}

function playCardChanges(changes) {
  for (const change of changes) {
    const run = workflows.snapshot.runs[change.runId];
    const session = run ? sessionOfRun(run) : null;
    const refs = session ? workflowCards.get(sessionKey(session)) : null;
    if (!refs) continue;
    if (change.type === "tool") restartAnimation(refs.endDot, "blip");
    if (change.type === "finished") restartAnimation(refs.card, "finish");
  }
}

function onCardGridClick(event) {
  const card = event.target.closest(".c-card");
  if (!card) return;
  const selected = new Set(workflows.selected);
  if (selected.has(card.dataset.session)) selected.delete(card.dataset.session);
  else selected.add(card.dataset.session);
  chooseSelection(selected);
}

function onAccountFilterClick(event) {
  const button = event.target.closest("button[data-account]");
  if (!button) return;
  workflows.accountFilter = button.dataset.account;
  for (const other of event.currentTarget.querySelectorAll("button")) other.setAttribute("aria-selected", String(other === button));
  workflows.filterKey = "";
  updateSessionCards();
}

function onHideIdleClick() {
  workflows.hideIdle = !workflows.hideIdle;
  updateSessionCards();
}

function onClearClick() {
  chooseSelection(new Set());
}

function onWatchClick() {
  element("wf-run-panel").scrollIntoView({ behavior: REDUCED_MOTION.matches ? "auto" : "smooth", block: "start" });
}

/* ---------- run list and run switcher ---------- */

function selectedRunIds() {
  const runIds = [];
  for (const session of workflows.snapshot.sessions) {
    if (!workflows.selected.has(sessionKey(session))) continue;
    for (const run of runsOfSession(session)) runIds.push(run.runId);
  }
  return runIds;
}

function chooseFocusRun(runIds) {
  if (runIds.includes(workflows.focusRunId)) return workflows.focusRunId;
  const live = runIds.find((runId) => isLiveRun(workflows.snapshot.runs[runId]));
  return live || runIds[0] || null;
}

function syncFocus(runIds) {
  const next = chooseFocusRun(runIds);
  if (next === workflows.focusRunId) return;
  closeAgentDrawer();
  hidePopover();
  workflows.focusRunId = next;
  workflows.builtKey = "";
}

function focusRun(runId) {
  if (runId === workflows.focusRunId) return;
  closeAgentDrawer();
  hidePopover();
  workflows.focusRunId = runId;
  workflows.builtKey = "";
  saveWorkflowChoices();
  renderWorkflows([]);
}

function syncSwitcher(runIds) {
  const key = runIds.join(",");
  const switcher = element("wf-run-switcher");
  switcher.hidden = runIds.length < 2;
  if (workflows.switcherKey === key) return;
  workflows.switcherKey = key;
  const buttons = runIds.map((runId) => buildSwitcherButton(workflows.snapshot.runs[runId]));
  switcher.replaceChildren(...buttons);
}

function buildSwitcherButton(run) {
  const session = sessionOfRun(run);
  const button = makeElement("button", "run-pick");
  button.type = "button";
  button.dataset.action = "pick-run";
  button.dataset.run = run.runId;
  const text = makeElement("span", "run-pick-text");
  text.append(makeElement("strong", null, session ? session.name : run.sessionId), makeElement("span", "mono muted", run.workflowName));
  const bar = makeElement("span", "run-pick-bar");
  bar.append(makeElement("span", "run-pick-fill"));
  button.append(makeElement("span", `dot ${accountClass(run.account || "")}`), text, makeElement("span", "run-pick-status"), bar);
  return button;
}

function updateSwitcher() {
  for (const button of element("wf-run-switcher").querySelectorAll(".run-pick")) {
    const run = workflows.snapshot.runs[button.dataset.run];
    if (run) updateSwitcherButton(button, run);
  }
}

function updateSwitcherButton(button, run) {
  const live = isLiveRun(run);
  const finished = countFinished(run.agents);
  const total = run.agents.length;
  const status = button.querySelector(".run-pick-status");
  const bar = button.querySelector(".run-pick-bar");
  button.setAttribute("aria-pressed", String(run.runId === workflows.focusRunId));
  setText(status, live ? `${finished}/${total}` : run.status || "done");
  status.dataset.live = String(live);
  bar.dataset.live = String(live);
  bar.firstElementChild.style.width = `${total ? Math.round((finished / total) * 100) : 100}%`;
}

function updateRunEmpty(runIds) {
  const empty = element("wf-run-empty");
  empty.hidden = runIds.length > 0;
  if (workflows.selected.size === 0) setText(empty, "Select one or more sessions above to see their workflow runs.");
  else setText(empty, "The selected sessions have no workflow runs yet.");
}

/* ---------- focused run ---------- */

function runStructureKey(run) {
  const phases = run.phases.map((phase) => phase.title).join(",");
  const agents = run.agents.map((agent) => `${agentKey(agent)}@${agent.phaseIndex}`).join(",");
  return `${run.runId}|${phases}|${agents}`;
}

function renderFocusedRun(changes) {
  const run = workflows.snapshot.runs[workflows.focusRunId];
  if (!run) return;
  const key = runStructureKey(run);
  let runChanges = changes.filter((change) => change.runId === run.runId && change.agentKey !== null);
  const rebuilt = workflows.builtKey !== key;
  if (rebuilt) {
    buildRunViews(run);
    workflows.builtKey = key;
    runChanges = [];
  }
  updateRunHeader(workflowParts.header, run);
  updateRunGraph(run);
  updateOrbit(run);
  updateGantt(run, runChanges);
  routeRunChanges(run, runChanges);
  updateFeed(run, rebuilt);
  updatePopover(run);
  updateOpenDrawer(run);
  applyFollow(run);
  markSelection();
}

function buildRunViews(run) {
  workflowParts.header = buildRunHeader();
  element("wf-run-header").replaceChildren(workflowParts.header);
  buildRunGraph(run);
  buildOrbit(run);
  buildGantt(run);
}

function routeRunChanges(run, changes) {
  for (const change of changes) {
    if (change.type === "start" && workflows.view === "columns") spawnDotsForAgent(runGraph.edges, runGraph.root, change.agentKey);
    handleOrbitChange(change);
  }
}

function updateOpenDrawer(run) {
  if (workflows.agentId === null) return;
  if (!findAgent(run, workflows.agentId)) return closeAgentDrawer();
  updateDetailBody(workflowParts.detail, run, workflows.agentId);
}

/* ---------- run header ---------- */

function buildRunHeader() {
  const header = makeElement("div", "run-head");
  const title = makeElement("div", "run-title");
  title.append(makeField("span", "chip", "account"), makeField("h3", "mono", "name"), makeField("span", "run-status", "status"));
  const stats = makeElement("dl", "run-stats");
  stats.append(makeStat("Agents done", "agents"), makeStat("Tokens", "tokens"), makeStat("Tool calls", "toolCalls"), makeStat("Elapsed", "elapsed"));
  header.append(title, stats, makeField("p", "muted small run-sub", "summary"));
  return header;
}

function runStatusText(run) {
  const limited = limitedAgent(run);
  if (isLiveRun(run) && limited) return `Paused: ${limited.limit.text || "usage limit reached"}`;
  if (isLiveRun(run)) return "Running";
  return `${capitalize(run.status || "finished")} ${formatAgo(Date.now() - runNowMs(run))}`;
}

function runSummaryText(run, session) {
  const where = session ? (session.project ? `${session.name} in ${session.project}.` : withFullStop(session.name)) : "";
  return [where, withFullStop(run.summary)].filter(Boolean).join(" ");
}

function updateRunHeader(header, run) {
  const session = sessionOfRun(run);
  const account = run.account || (session && session.account) || "";
  setField(header, "account", capitalize(account)).className = `chip ${accountClass(account)}`;
  setField(header, "name", run.workflowName);
  const status = setField(header, "status", runStatusText(run));
  status.dataset.live = isLiveRun(run) && limitedAgent(run) ? "limit" : String(isLiveRun(run));
  setField(header, "summary", runSummaryText(run, session));
  setField(header, "agents", `${countFinished(run.agents)} / ${run.agents.length}`);
  setField(header, "tokens", formatTokens(run.totalTokens));
  setField(header, "toolCalls", String(run.totalToolCalls || 0));
  setField(header, "elapsed", formatMilliseconds(runNowMs(run) - runStartMs(run)));
}

function buildLegend(states) {
  const legend = makeElement("div", "legend");
  for (const name of states) {
    const item = makeElement("span");
    const swatch = makeElement("i");
    swatch.dataset.state = name;
    item.append(swatch, document.createTextNode(AGENT_STATE_NAMES[name]));
    legend.append(item);
  }
  return legend;
}

/* ---------- terminal card ---------- */

function createTerminalShell() {
  const node = makeElement("article", "term");
  const head = makeElement("header", "term-head");
  head.append(makeStateGlyph(), makeElement("span", "term-label"), makeElement("span", "term-time"));
  const body = makeElement("div", "term-body");
  body.append(makeElement("ol", "term-lines"));
  const foot = makeElement("footer", "term-foot");
  const numbers = makeElement("span", "term-numbers");
  numbers.append(makeElement("span", "term-tokens", "0"), makeElement("span", null, " tok  "), makeElement("span", "term-calls", "0"), makeElement("span", null, " calls"));
  foot.append(numbers, makeElement("span", "term-status"));
  node.append(head, body, foot);
  return node;
}

function createTerminalNode(agent) {
  const node = createTerminalShell();
  node.dataset.action = "open-agent";
  node.dataset.agent = agentKey(agent);
  node.tabIndex = 0;
  node.setAttribute("role", "button");
  node.setAttribute("aria-label", `Open ${agent.label}`);
  return node;
}

function resetTerminal(node) {
  node.dataset.state = "";
  node.dataset.toolCalls = "0";
  const list = node.querySelector(".term-lines");
  list.dataset.lastKey = "";
  list.dataset.placeholder = "";
  node.querySelector(".term-tokens").dataset.value = "";
  node.querySelector(".term-status").dataset.state = "";
  for (const transition of TERMINAL_TRANSITIONS) node.classList.remove(transition);
}

function restartTransition(node, className) {
  if (REDUCED_MOTION.matches) return;
  for (const transition of TERMINAL_TRANSITIONS) node.classList.remove(transition);
  node.getBoundingClientRect();
  node.classList.add(className);
}

function setStateClass(node, agentState) {
  node.classList.remove("state-pending", "state-running", "state-done", "state-failed");
  node.classList.add(`state-${agentState}`);
}

function markStateChange(node, agentState) {
  if (agentState === "running") restartTransition(node, "is-started");
  if (agentState === "done" || agentState === "failed") restartTransition(node, "is-finished");
}

function renderTerminal(node, agent, run) {
  const previousState = node.dataset.state || "";
  const previousCalls = Number(node.dataset.toolCalls || 0);
  if (previousState !== agent.state) {
    for (const transition of TERMINAL_TRANSITIONS) node.classList.remove(transition);
  }
  setStateClass(node, agent.state);
  updateTerminalNode(node, agent, run);
  if (previousState && previousState !== agent.state) markStateChange(node, agent.state);
  const hasNewCall = previousState === agent.state && agent.state === "running" && agent.toolCalls > previousCalls;
  if (hasNewCall) restartTransition(node, "is-updated");
  node.dataset.state = agent.state;
  node.dataset.toolCalls = String(agent.toolCalls);
}

function updateTerminalNode(node, agent, run) {
  setText(node.querySelector(".term-label"), agent.label);
  setText(node.querySelector(".term-time"), agent.startedAt ? formatMilliseconds(agentRunningMs(agent, runNowMs(run))) : "");
  setText(node.querySelector(".term-calls"), String(agent.toolCalls));
  setCounterTarget(node.querySelector(".term-tokens"), agent.tokens);
  updateTerminalLines(node.querySelector(".term-lines"), agent, run);
  updateTerminalStatus(node.querySelector(".term-status"), displayState(agent), agent);
}

function terminalPlaceholder(run, agent) {
  const shown = displayState(agent);
  if (shown === "running") return "starting";
  if (shown === "limited") return "usage limit";
  if (shown === "queued") return "waits for a free slot";
  if (shown !== "pending") return "no tool calls";
  const dependency = findDependency(run, agent);
  if (dependency) return `waits for ${dependency.label}`;
  return agent.phaseIndex > 1 ? `waits for phase ${agent.phaseIndex - 1}` : "waiting";
}

function createTerminalLine(tool) {
  const line = makeElement("li", "term-line");
  line.append(makeElement("span", "prompt", ">"), makeElement("span", "term-tool", tool.name || "tool"), makeElement("span", "term-summary", tool.summary || ""));
  return line;
}

function showTerminalPlaceholder(list, text) {
  if (list.dataset.placeholder === text) return;
  list.dataset.placeholder = text;
  list.dataset.lastKey = "";
  const line = makeElement("li", "term-line is-placeholder");
  line.append(makeElement("span", "prompt", ">"), makeElement("span", "term-summary", text));
  list.replaceChildren(line);
}

function updateTerminalLines(list, agent, run) {
  const history = agent.tools;
  if (!history.length) return showTerminalPlaceholder(list, terminalPlaceholder(run, agent));
  const lastKey = toolKey(history[history.length - 1]);
  if (list.dataset.lastKey === lastKey) return;
  const hadCalls = Boolean(list.dataset.lastKey);
  list.dataset.placeholder = "";
  list.dataset.lastKey = lastKey;
  list.replaceChildren(...history.slice(-TERMINAL_LINE_COUNT).map(createTerminalLine));
  if (!hadCalls) return;
  list.lastElementChild.classList.add("is-new");
  restartAnimation(list, "is-scrolling");
}

function updateTerminalStatus(status, shownState, agent) {
  if (status.dataset.state === shownState) return;
  status.dataset.state = shownState;
  status.textContent = TERMINAL_STATUS_TEXT[shownState];
  status.title = shownState === "failed" ? agent.resultPreview || "failed" : TERMINAL_STATUS_TEXT[shownState];
  if (shownState === "running") status.append(makeElement("span", "caret"));
}

/* ---------- counting numbers ---------- */

function writeCounter(node, value) {
  node.dataset.value = String(value);
  node.textContent = formatTokens(value);
}

function setCounterTarget(node, value) {
  const current = Number(node.dataset.value || 0);
  const running = workflows.counters.get(node);
  if (running && running.to === value) return;
  const hasValue = Boolean(node.dataset.value);
  if (!hasValue || value <= current || REDUCED_MOTION.matches) {
    workflows.counters.delete(node);
    writeCounter(node, value);
    return;
  }
  workflows.counters.set(node, { from: current, to: value, start: performance.now() });
  requestCounterFrame();
}

function requestCounterFrame() {
  if (workflows.counterFrameRequested) return;
  workflows.counterFrameRequested = true;
  requestAnimationFrame(stepCounters);
}

function easeOut(progress) {
  return 1 - Math.pow(1 - progress, 3);
}

function stepCounters() {
  const time = performance.now();
  workflows.counterFrameRequested = false;
  for (const [node, counter] of workflows.counters) {
    const progress = Math.min(1, Math.max(0, (time - counter.start) / COUNTER_ANIMATION_MS));
    writeCounter(node, Math.round(counter.from + (counter.to - counter.from) * easeOut(progress)));
    if (progress >= 1 || !node.isConnected) workflows.counters.delete(node);
  }
  if (workflows.counters.size) requestCounterFrame();
}

/* ---------- phase columns with terminal cards ---------- */

function buildPhaseHead(phase, phaseIndex) {
  const head = makeElement("div", "phase-head");
  const count = makeElement("span", "phase-count", "0 / 0");
  const bar = makeElement("div", "phase-bar");
  const fill = makeElement("span");
  bar.appendChild(fill);
  head.append(makeElement("span", "phase-title", `${phaseIndex}. ${phase.title}`), count, makeElement("span", "phase-detail", phase.detail || ""), bar);
  return { element: head, count, bar, fill };
}

function buildRunGraph(run) {
  runGraph.runId = run.runId;
  runGraph.root = element("wf-dag-root");
  runGraph.nodes = new Map();
  runGraph.heads = new Map();
  runGraph.edges = [];
  runGraph.svg = makeSvg("svg", { class: "edge-layer", "aria-hidden": "true" });
  const grid = makeElement("div", "dag-grid");
  const columns = run.phases.length;
  runGraph.root.style.minWidth = `${columns * DAG_COLUMN_MIN + Math.max(0, columns - 1) * DAG_COLUMN_GAP}px`;
  for (let phaseIndex = 1; phaseIndex <= columns; phaseIndex += 1) grid.appendChild(buildDagColumn(run, phaseIndex));
  runGraph.root.replaceChildren(runGraph.svg, grid);
  layoutDagEdges();
}

function buildDagColumn(run, phaseIndex) {
  const column = makeElement("div", "dag-column");
  const head = buildPhaseHead(run.phases[phaseIndex - 1], phaseIndex);
  runGraph.heads.set(phaseIndex, head);
  const stack = makeElement("div", "dag-stack");
  for (const agent of agentsInPhase(run, phaseIndex)) {
    const node = createTerminalNode(agent);
    runGraph.nodes.set(agentKey(agent), node);
    stack.appendChild(node);
  }
  column.append(head.element, stack);
  return column;
}

function relativeBox(node, container) {
  const box = node.getBoundingClientRect();
  const origin = container.getBoundingClientRect();
  const left = box.left - origin.left;
  const top = box.top - origin.top;
  return { left, top, right: left + box.width, bottom: top + box.height, centerY: top + box.height / 2 };
}

function horizontalCurve(startX, startY, endX, endY) {
  const middleX = (startX + endX) / 2;
  return `M ${startX} ${startY} C ${middleX} ${startY}, ${middleX} ${endY}, ${endX} ${endY}`;
}

function currentRun() {
  if (!workflows.snapshot || workflows.focusRunId === null) return null;
  return workflows.snapshot.runs[workflows.focusRunId] || null;
}

function layoutDagEdges() {
  const run = currentRun();
  if (!run || !runGraph.root || !runGraph.svg || runGraph.runId !== run.runId) return;
  if (workflows.view !== "columns" || runGraph.root.getClientRects().length === 0) return;
  runGraph.svg.replaceChildren();
  runGraph.edges = [];
  for (const agent of run.agents) addDagEdgesFor(run, agent);
  applyEdgeStates(run, runGraph.edges);
}

function addDagEdgesFor(run, agent) {
  const target = runGraph.nodes.get(agentKey(agent));
  for (const source of edgeSources(run, agent)) {
    const from = relativeBox(runGraph.nodes.get(agentKey(source)), runGraph.root);
    const to = relativeBox(target, runGraph.root);
    addEdge(runGraph.edges, runGraph.svg, agentKey(agent), horizontalCurve(from.right, from.centerY, to.left, to.centerY));
  }
}

function addEdge(edges, svg, targetKey, pathData) {
  const path = makeSvg("path", { d: pathData, class: "edge pending" });
  svg.appendChild(path);
  edges.push({ targetKey, path, pathData });
}

function edgeClassFor(shownState) {
  if (shownState === "running") return "edge active";
  if (shownState === "queued") return "edge pending";
  return `edge ${shownState}`;
}

function applyEdgeStates(run, edges) {
  for (const edge of edges) {
    const target = findAgent(run, edge.targetKey);
    const className = edgeClassFor(target ? displayState(target) : "pending");
    if (edge.path.getAttribute("class") !== className) edge.path.setAttribute("class", className);
  }
}

function spawnFlowDot(layer, pathData) {
  if (REDUCED_MOTION.matches || !layer) return;
  const dot = makeElement("div", "flow-dot");
  dot.style.offsetPath = `path("${pathData}")`;
  dot.addEventListener("animationend", removeFlowDot);
  layer.appendChild(dot);
}

function removeFlowDot(event) {
  event.target.remove();
}

function spawnDotsForAgent(edges, layer, key) {
  for (const edge of edges) {
    if (edge.targetKey === key) spawnFlowDot(layer, edge.pathData);
  }
}

function updatePhaseBar(head, agents) {
  const finished = countFinished(agents);
  setText(head.count, `${finished} / ${agents.length}`);
  head.fill.style.width = `${agents.length ? (finished / agents.length) * 100 : 0}%`;
  head.bar.classList.toggle("complete", agents.length > 0 && finished === agents.length);
}

function updateRunGraph(run) {
  for (const agent of run.agents) renderTerminal(runGraph.nodes.get(agentKey(agent)), agent, run);
  for (const [phaseIndex, head] of runGraph.heads) updatePhaseBar(head, agentsInPhase(run, phaseIndex));
  applyEdgeStates(run, runGraph.edges);
}

/* ---------- orbit ---------- */

function polarPoint(angleDegrees, radius) {
  const radians = (angleDegrees * Math.PI) / 180;
  return { x: ORBIT_WIDTH / 2 + Math.cos(radians) * radius, y: ORBIT_HEIGHT / 2 + Math.sin(radians) * radius };
}

function hasCenterPhase(run) {
  return run.phases.length > 1 && agentsInPhase(run, run.phases.length).length === 1;
}

function ringRadius(run, phaseIndex) {
  const ringCount = hasCenterPhase(run) ? run.phases.length - 1 : run.phases.length;
  if (phaseIndex > ringCount) return 0;
  if (ringCount === 1) return ORBIT_OUTER_RADIUS;
  return ORBIT_OUTER_RADIUS - ((phaseIndex - 1) * (ORBIT_OUTER_RADIUS - ORBIT_INNER_RADIUS)) / (ringCount - 1);
}

function evenAngle(position, count) {
  return -90 + 180 / count + (position * 360) / count;
}

function computeOrbitLayout(run) {
  const items = laneItems(run);
  const positions = new Map();
  for (let phaseIndex = 1; phaseIndex <= run.phases.length; phaseIndex += 1) {
    const agents = agentsInPhase(run, phaseIndex);
    const radius = ringRadius(run, phaseIndex);
    agents.forEach((agent, position) => positions.set(agentKey(agent), placeOrbitAgent(items, agents.length, radius, agent, position)));
  }
  return positions;
}

function placeOrbitAgent(items, count, radius, agent, position) {
  const itemPosition = items.indexOf(itemName(agent));
  let angle = itemPosition !== -1 ? evenAngle(itemPosition, items.length) : evenAngle(position, count) + 90 / count;
  if (itemPosition === -1 && count === 1) angle = 90;
  const point = polarPoint(angle, radius);
  return { x: point.x, y: point.y, angle, radius };
}

function orbitEdgePath(source, target) {
  if (Math.abs(source.angle - target.angle) < 0.01 || target.radius === 0) {
    return `M ${source.x} ${source.y} L ${target.x} ${target.y}`;
  }
  const control = polarPoint(source.angle, target.radius);
  return `M ${source.x} ${source.y} Q ${control.x} ${control.y} ${target.x} ${target.y}`;
}

function appendOrbitRings(run, svg) {
  for (let phaseIndex = 1; phaseIndex <= run.phases.length; phaseIndex += 1) {
    const radius = ringRadius(run, phaseIndex);
    if (radius > 0) svg.appendChild(makeSvg("circle", { class: "ring", cx: ORBIT_WIDTH / 2, cy: ORBIT_HEIGHT / 2, r: radius }));
  }
}

function appendOrbitRingLabels(run, svg) {
  for (let phaseIndex = 1; phaseIndex <= run.phases.length; phaseIndex += 1) {
    const radius = ringRadius(run, phaseIndex);
    if (radius === 0) continue;
    const label = makeSvg("text", { class: "ring-label", x: ORBIT_WIDTH / 2, y: ORBIT_HEIGHT / 2 - radius + 4, "text-anchor": "middle" });
    label.textContent = run.phases[phaseIndex - 1].title;
    svg.appendChild(label);
  }
}

function textAnchorFor(angle) {
  const cosine = Math.cos((angle * Math.PI) / 180);
  if (cosine > 0.3) return "start";
  return cosine < -0.3 ? "end" : "middle";
}

function appendItemLabel(svg, count, item, position) {
  const angle = evenAngle(position, count);
  const point = polarPoint(angle, ORBIT_OUTER_RADIUS + 16);
  const label = makeSvg("text", { class: "item-label", x: point.x, y: point.y, "text-anchor": textAnchorFor(angle), "dominant-baseline": "middle" });
  label.textContent = item;
  orbitView.labels.set(item, label);
  svg.appendChild(label);
}

function appendItemLabels(run, svg) {
  const items = laneItems(run);
  items.forEach((item, position) => appendItemLabel(svg, items.length, item, position));
}

function appendOrbitHub(run, svg) {
  const center = polarPoint(0, 0);
  orbitView.arcLength = 2 * Math.PI * HUB_RADIUS;
  svg.appendChild(makeSvg("circle", { class: "hub-track", cx: center.x, cy: center.y, r: HUB_RADIUS }));
  orbitView.arc = makeSvg("circle", {
    class: "hub-arc", cx: center.x, cy: center.y, r: HUB_RADIUS,
    "stroke-dasharray": orbitView.arcLength, "stroke-dashoffset": orbitView.arcLength,
    transform: `rotate(-90 ${center.x} ${center.y})`,
  });
  svg.appendChild(orbitView.arc);
  orbitView.hubText = null;
  if (hasCenterPhase(run)) return;
  orbitView.hubText = makeSvg("text", { class: "hub-text", x: center.x, y: center.y + 5, "text-anchor": "middle" });
  svg.appendChild(orbitView.hubText);
}

function buildOrbitNode(agent, position, isCenter) {
  const group = makeSvg("g", {
    class: "orbit-node", "data-state": displayState(agent), "data-action": "open-agent", "data-agent": agentKey(agent),
    tabindex: "0", role: "button", "aria-label": `Open ${agent.label}`,
  });
  const coreRadius = isCenter ? 12 : 7;
  group.appendChild(makeSvg("circle", { class: "orbit-hit", cx: position.x, cy: position.y, r: coreRadius + 7 }));
  group.appendChild(makeSvg("circle", { class: "orbit-ring-select", cx: position.x, cy: position.y, r: coreRadius + 4 }));
  group.appendChild(makeSvg("circle", { class: "orbit-halo", cx: position.x, cy: position.y, r: coreRadius }));
  group.appendChild(makeSvg("circle", { class: "orbit-core", cx: position.x, cy: position.y, r: coreRadius }));
  return group;
}

function orbitLabelPlacement(position, isCenter) {
  if (isCenter) return { x: position.x, y: position.y + HUB_RADIUS + 18, anchor: "middle" };
  const point = polarPoint(position.angle, position.radius + 14);
  return { x: point.x, y: point.y + 4, anchor: textAnchorFor(position.angle) };
}

function appendOrbitNodeLabel(svg, agent, position, isCenter) {
  const placement = orbitLabelPlacement(position, isCenter);
  const label = makeSvg("text", { class: "center-label", x: placement.x, y: placement.y, "text-anchor": placement.anchor });
  label.textContent = agent.label;
  svg.appendChild(label);
}

function appendOrbitEdges(run, positions) {
  for (const agent of run.agents) {
    for (const source of edgeSources(run, agent)) {
      const pathData = orbitEdgePath(positions.get(agentKey(source)), positions.get(agentKey(agent)));
      addEdge(orbitView.edges, orbitView.svg, agentKey(agent), pathData);
    }
  }
}

function appendOrbitNodes(run, positions) {
  const centerPhase = hasCenterPhase(run) ? run.phases.length : 0;
  const items = laneItems(run);
  for (const agent of run.agents) {
    const isCenter = agent.phaseIndex === centerPhase;
    const position = positions.get(agentKey(agent));
    const node = buildOrbitNode(agent, position, isCenter);
    orbitView.nodes.set(agentKey(agent), node);
    orbitView.svg.appendChild(node);
    if (isCenter || !items.includes(itemName(agent))) appendOrbitNodeLabel(orbitView.svg, agent, position, isCenter);
  }
}

function buildOrbit(run) {
  const root = element("wf-orbit-root");
  const positions = computeOrbitLayout(run);
  orbitView.root = root;
  orbitView.nodes = new Map();
  orbitView.labels = new Map();
  orbitView.edges = [];
  orbitView.positions = positions;
  orbitView.svg = makeSvg("svg", { class: "orbit-svg", width: ORBIT_WIDTH, height: ORBIT_HEIGHT, "aria-label": "Run graph as rings" });
  appendOrbitRings(run, orbitView.svg);
  appendOrbitHub(run, orbitView.svg);
  appendOrbitEdges(run, positions);
  appendOrbitRingLabels(run, orbitView.svg);
  appendItemLabels(run, orbitView.svg);
  appendOrbitNodes(run, positions);
  orbitView.popover = createTerminalShell();
  orbitView.popover.classList.add("orbit-pop");
  orbitView.popover.hidden = true;
  orbitView.popover.setAttribute("aria-hidden", "true");
  root.replaceChildren(orbitView.svg, orbitView.popover);
  workflows.hoverAgentId = null;
  buildOrbitPhases(run);
}

function buildOrbitPhaseRow(phase, phaseIndex) {
  const row = makeElement("div", "orbit-phase");
  const count = makeElement("span", "phase-count", "");
  const bar = makeElement("div", "phase-bar");
  const fill = makeElement("span");
  bar.appendChild(fill);
  row.append(makeElement("span", null, `${phaseIndex}. ${phase.title}`), count, bar);
  return { element: row, count, bar, fill };
}

function buildOrbitPhases(run) {
  orbitView.phases = new Map();
  const rows = run.phases.map((phase, position) => {
    const row = buildOrbitPhaseRow(phase, position + 1);
    orbitView.phases.set(position + 1, row);
    return row.element;
  });
  element("wf-orbit-phases").replaceChildren(...rows);
}

function updateOrbitItemLabels(run) {
  for (const [item, label] of orbitView.labels) {
    const busy = run.agents.some((agent) => itemName(agent) === item && agent.state === "running");
    label.classList.toggle("busy", busy);
  }
}

function updateOrbit(run) {
  for (const agent of run.agents) {
    const node = orbitView.nodes.get(agentKey(agent));
    const shown = displayState(agent);
    if (node.getAttribute("data-state") !== shown) node.setAttribute("data-state", shown);
  }
  applyEdgeStates(run, orbitView.edges);
  updateOrbitItemLabels(run);
  const share = run.agents.length ? countFinished(run.agents) / run.agents.length : 0;
  orbitView.arc.setAttribute("stroke-dashoffset", String(orbitView.arcLength * (1 - share)));
  const percent = `${Math.round(share * 100)}%`;
  setText(element("wf-orbit-percent"), percent);
  if (orbitView.hubText) setText(orbitView.hubText, percent);
  for (const [phaseIndex, row] of orbitView.phases) updatePhaseBar(row, agentsInPhase(run, phaseIndex));
}

function handleOrbitChange(change) {
  const node = orbitView.nodes.get(change.agentKey);
  if (!node) return;
  if (change.type === "start") {
    restartAnimation(node, "appear");
    if (workflows.view === "orbit") spawnDotsForAgent(orbitView.edges, orbitView.root, change.agentKey);
  }
  if (change.type === "tool") restartAnimation(node, "tick");
}

/* ---------- activity feed and run log, from the times in the data ---------- */

function startText(agent) {
  const queued = agentQueuedMs(agent, agent.startedAt);
  return queued >= 1000 ? `started after ${formatMilliseconds(queued)} in queue` : "started";
}

function addAgentEvents(events, agent) {
  const key = agentKey(agent);
  const base = { agentKey: key, label: agent.label };
  if (agent.startedAt) events.push({ ...base, id: `${key}/start`, at: agent.startedAt, kind: "start", text: startText(agent) });
  for (const tool of agent.tools) {
    if (tool.at) events.push({ ...base, id: `${key}/tool/${toolKey(tool)}`, at: tool.at, kind: "tool", tool });
  }
  if (agent.state === "done" && agent.endedAt) {
    const text = `done in ${formatMilliseconds(agentRunningMs(agent, agent.endedAt))}, ${pluralize(agent.toolCalls, "tool call")}`;
    events.push({ ...base, id: `${key}/done`, at: agent.endedAt, kind: "done", text });
  }
  if (agent.state === "failed") {
    events.push({ ...base, id: `${key}/failed`, at: agent.endedAt || agent.startedAt || 0, kind: "failed", text: `failed: ${agent.resultPreview || "no result"}` });
  }
}

function agentEvents(run) {
  const events = [];
  for (const agent of run.agents) addAgentEvents(events, agent);
  return events.sort((first, second) => first.at - second.at);
}

function runLogEvents(run) {
  const events = agentEvents(run);
  const start = runStartMs(run);
  events.unshift({ id: "run/start", at: start, kind: "run", label: "", agentKey: null, text: "Run started" });
  if (!isLiveRun(run)) {
    const text = `Run ${run.status || "finished"} after ${formatMilliseconds(runNowMs(run) - start)}`;
    events.push({ id: "run/end", at: runNowMs(run), kind: "run", label: "", agentKey: null, text });
  }
  return events;
}

function eventText(event) {
  if (event.kind === "tool") return `${event.tool.name || "tool"} ${event.tool.summary || ""}`;
  return event.text;
}

function feedText(event, run) {
  if (event.kind === "done") {
    const agent = findAgent(run, event.agentKey);
    return `finished, ${formatTokens(agent ? agent.tokens : 0)} tokens`;
  }
  if (event.kind === "start") return "started";
  return eventText(event);
}

function buildFeedItem(run, event, isNew) {
  const kind = event.kind === "tool" ? "tool" : event.kind;
  const item = makeElement("li", isNew ? `feed-in ${kind}` : kind);
  item.append(makeElement("span", "feed-time", formatMilliseconds(event.at - runStartMs(run))), makeElement("span", "feed-dot"));
  const text = makeElement("span", "feed-text");
  text.append(makeElement("b", null, event.label), document.createTextNode(feedText(event, run)));
  item.append(text);
  return item;
}

function updateFeed(run, rebuilt) {
  const feed = element("wf-orbit-feed");
  const events = agentEvents(run).slice(-FEED_LIMIT).reverse();
  const key = events.map((event) => event.id).join(",");
  const isFresh = rebuilt || workflows.feedRunId !== run.runId;
  if (!isFresh && feed.dataset.key === key) return;
  feed.dataset.key = key;
  const seen = isFresh ? new Set(events.map((event) => event.id)) : workflows.feedSeen;
  const items = events.map((event) => buildFeedItem(run, event, !seen.has(event.id) && !REDUCED_MOTION.matches));
  feed.replaceChildren(...(items.length ? items : [makeElement("li", "feed-empty", "No activity yet.")]));
  workflows.feedRunId = run.runId;
  workflows.feedSeen = new Set([...seen, ...events.map((event) => event.id)]);
}

/* ---------- orbit popover: the terminal card on hover ---------- */

function handleOrbitPointer(event) {
  const node = event.target.closest(".orbit-node");
  const key = node ? node.dataset.agent : null;
  if (key === workflows.hoverAgentId) return;
  workflows.hoverAgentId = key;
  if (key === null) return hidePopover();
  const run = currentRun();
  if (!run || !orbitView.popover) return;
  resetTerminal(orbitView.popover);
  placePopover(key);
  updatePopover(run);
}

function hidePopover() {
  workflows.hoverAgentId = null;
  if (orbitView.popover) orbitView.popover.hidden = true;
}

function placePopover(key) {
  const position = orbitView.positions.get(key);
  if (!position) return;
  const left = position.x < ORBIT_WIDTH / 2 + 40 ? position.x + 18 : position.x - 18 - POPOVER_WIDTH;
  const top = Math.min(Math.max(position.y - POPOVER_HEIGHT / 2, 0), ORBIT_HEIGHT - POPOVER_HEIGHT);
  orbitView.popover.style.left = `${Math.max(0, Math.min(left, ORBIT_WIDTH - POPOVER_WIDTH))}px`;
  orbitView.popover.style.top = `${top}px`;
}

function updatePopover(run) {
  if (workflows.hoverAgentId === null || !orbitView.popover) return;
  const agent = findAgent(run, workflows.hoverAgentId);
  if (!agent) return hidePopover();
  orbitView.popover.hidden = false;
  renderTerminal(orbitView.popover, agent, run);
}

/* ---------- Gantt timeline ---------- */

function niceSpan(elapsedSeconds) {
  const target = elapsedSeconds + 8;
  for (const option of SPAN_OPTIONS) {
    if (option >= target) return option;
  }
  return Math.ceil(target / 600) * 600;
}

function timelineWindow(run) {
  const start = runStartMs(run);
  const now = runNowMs(run);
  return { start, now, span: niceSpan((now - start) / 1000), live: isLiveRun(run) };
}

function toPercent(moment, timeline) {
  return ((moment - timeline.start) / 1000 / timeline.span) * 100;
}

function chooseAxisStep(span) {
  for (const step of AXIS_STEPS) {
    if (span / step <= 6) return step;
  }
  return Math.ceil(span / 6 / 3600) * 3600;
}

function renderAxis(axis, timeline) {
  const key = String(timeline.span);
  if (axis.dataset.span === key) return;
  axis.dataset.span = key;
  const step = chooseAxisStep(timeline.span);
  const labels = [];
  for (let seconds = 0; seconds <= timeline.span; seconds += step) {
    const label = makeElement("span", null, formatClock(seconds));
    label.style.left = `${(seconds / timeline.span) * 100}%`;
    if (seconds === 0) label.classList.add("first");
    if (seconds + step > timeline.span && seconds / timeline.span > 0.94) label.classList.add("last");
    labels.push(label);
  }
  axis.replaceChildren(...labels);
}

function renderGridlines(container, timeline) {
  const key = String(timeline.span);
  if (container.dataset.span === key) return;
  container.dataset.span = key;
  const step = chooseAxisStep(timeline.span);
  const lines = [];
  for (let seconds = step; seconds < timeline.span; seconds += step) {
    const line = makeElement("span", "gridline");
    line.style.left = `${(seconds / timeline.span) * 100}%`;
    lines.push(line);
  }
  container.replaceChildren(...lines);
}

function placeNowLine(line, timeline) {
  line.style.left = `${toPercent(timeline.now, timeline)}%`;
  line.classList.toggle("ended", !timeline.live);
  setText(line.querySelector(".now-tag"), timeline.live ? formatMilliseconds(timeline.now - timeline.start) : "end");
}

function placeSegment(segment, from, to, timeline, keepWhenEmpty) {
  if (!from || (to - from <= 0 && !keepWhenEmpty)) {
    segment.classList.add("is-hidden");
    return;
  }
  segment.classList.remove("is-hidden");
  segment.style.left = `${toPercent(from, timeline)}%`;
  segment.style.width = `${Math.max(0, toPercent(to, timeline) - toPercent(from, timeline))}%`;
}

// The queued part is shown only when the run file says when the agent was queued.
function placeAgentBars(bars, agent, timeline) {
  const hasQueue = agent.queuedAt !== null && agent.queuedAt !== undefined;
  placeSegment(bars.queued, hasQueue ? agent.queuedAt : null, agent.startedAt || timeline.now, timeline, false);
  placeSegment(bars.run, agent.startedAt, agentEndMs(agent, timeline.now), timeline, true);
  bars.run.dataset.state = agent.state;
}

function phaseSpan(run, phaseIndex, now) {
  let from = null;
  let to = null;
  let open = false;
  for (const agent of agentsInPhase(run, phaseIndex)) {
    const begin = agent.queuedAt || agent.startedAt;
    if (begin && (from === null || begin < from)) from = begin;
    if (agent.state === "running") open = true;
    if (agent.endedAt && (to === null || agent.endedAt > to)) to = agent.endedAt;
  }
  if (from === null) return null;
  return { from, to: open || to === null ? now : to };
}

function placePhaseBands(run, timeline) {
  for (const [phaseIndex, band] of ganttView.phaseBands) {
    const span = phaseSpan(run, phaseIndex, timeline.now);
    if (span) placeSegment(band, span.from, span.to, timeline, true);
    else band.classList.add("is-hidden");
  }
}

function createBars(container) {
  const queued = makeElement("span", "seg seg-queued is-hidden");
  const running = makeElement("span", "seg seg-run is-hidden");
  container.append(queued, running);
  return { queued, run: running };
}

function buildGanttFrame(rowCount) {
  const grid = makeElement("div", "gantt-grid");
  const nowLayer = makeElement("div", "gantt-now");
  const nowLine = makeElement("div", "now-line");
  nowLine.append(makeElement("span", "now-tag"));
  nowLayer.append(nowLine);
  grid.style.gridRow = `1 / span ${rowCount}`;
  nowLayer.style.gridRow = `1 / span ${rowCount}`;
  ganttView.gridlines = grid;
  ganttView.nowLine = nowLine;
  return [grid, nowLayer];
}

function ganttPhaseOrder(run) {
  const order = run.phases.map((phase, position) => position + 1);
  return workflows.newestFirst ? order.reverse() : order;
}

function ganttAgentOrder(run, phaseIndex) {
  const agents = agentsInPhase(run, phaseIndex);
  return workflows.newestFirst ? agents.reverse() : agents;
}

function syncNewestFirstButton() {
  element("wf-newest-first").setAttribute("aria-pressed", String(workflows.newestFirst));
}

function setNewestFirst(isOn) {
  workflows.newestFirst = isOn;
  syncNewestFirstButton();
  saveWorkflowChoices();
  const run = currentRun();
  if (!run) return;
  buildGantt(run);
  updateGantt(run, []);
  markSelection();
}

function buildGantt(run) {
  ganttView.bars = new Map();
  ganttView.phaseBands = new Map();
  const gantt = makeElement("div", "gantt");
  const corner = makeElement("div", "gantt-corner muted small", "Agent");
  ganttView.axis = makeElement("div", "axis");
  corner.style.gridArea = "1 / 1";
  ganttView.axis.style.gridArea = "1 / 2";
  gantt.append(corner, ganttView.axis);
  let rowCount = 1;
  for (const phaseIndex of ganttPhaseOrder(run)) {
    rowCount += 1;
    appendGanttPhaseRow(gantt, run, phaseIndex, rowCount);
    for (const agent of ganttAgentOrder(run, phaseIndex)) {
      rowCount += 1;
      appendGanttRow(gantt, agent, rowCount);
    }
  }
  gantt.append(...buildGanttFrame(rowCount));
  element("wf-gantt-root").replaceChildren(gantt);
}

function appendGanttPhaseRow(gantt, run, phaseIndex, rowNumber) {
  const phase = run.phases[phaseIndex - 1];
  const label = makeElement("div", "gantt-phase-label");
  label.append(makeElement("span", "phase-num", String(phaseIndex)), makeElement("span", null, phase.title), makeElement("span", "muted small", phase.detail || ""));
  const track = makeElement("div", "gantt-phase-track");
  const band = makeElement("span", "phase-band is-hidden");
  track.append(band);
  ganttView.phaseBands.set(phaseIndex, band);
  label.style.gridRow = String(rowNumber);
  track.style.gridRow = String(rowNumber);
  gantt.append(label, track);
}

function appendGanttRow(gantt, agent, rowNumber) {
  const key = agentKey(agent);
  const label = makeElement("button", "gantt-label");
  label.type = "button";
  label.dataset.action = "open-agent";
  label.dataset.agent = key;
  label.append(makeElement("span", "state-dot"), makeElement("span", "node-label", agent.label), makeElement("span", "node-meta"));
  const track = makeElement("div", "gantt-track");
  track.dataset.action = "open-agent";
  track.dataset.agent = key;
  track.tabIndex = -1;
  const bars = createBars(track);
  bars.label = label;
  bars.track = track;
  bars.marks = new Map();
  label.style.gridRow = String(rowNumber);
  track.style.gridRow = String(rowNumber);
  ganttView.bars.set(key, bars);
  gantt.append(label, track);
}

function syncToolMarks(bars, agent, timeline, animate) {
  const keys = new Set();
  for (const tool of agent.tools) {
    if (!tool.at) continue;
    const key = toolKey(tool);
    keys.add(key);
    if (!bars.marks.has(key)) bars.marks.set(key, addToolMark(bars.track, animate));
    bars.marks.get(key).style.left = `${toPercent(tool.at, timeline)}%`;
  }
  for (const [key, mark] of bars.marks) {
    if (keys.has(key)) continue;
    mark.remove();
    bars.marks.delete(key);
  }
}

function addToolMark(track, fresh) {
  const mark = makeElement("span", fresh && !REDUCED_MOTION.matches ? "mark fresh" : "mark");
  track.append(mark);
  return mark;
}

function ganttMetaText(agent, now) {
  if (!agent.startedAt && (agent.queuedAt === null || agent.queuedAt === undefined)) return "";
  if (!agent.startedAt) return `q ${formatMilliseconds(agentQueuedMs(agent, now))}`;
  return formatMilliseconds(agentRunningMs(agent, now));
}

function updateGanttAgent(agent, timeline, changedKeys) {
  const bars = ganttView.bars.get(agentKey(agent));
  if (!bars) return;
  bars.label.dataset.state = displayState(agent);
  placeAgentBars(bars, agent, timeline);
  syncToolMarks(bars, agent, timeline, changedKeys.has(agentKey(agent)));
  setText(bars.label.querySelector(".node-meta"), ganttMetaText(agent, timeline.now));
}

function applyGanttChange(change) {
  const bars = ganttView.bars.get(change.agentKey);
  if (!bars) return;
  if (change.type === "start") restartAnimation(bars.run, "grow-in");
  if (change.type === "done" || change.type === "failed") restartAnimation(bars.run, "seg-settle");
}

function updateGantt(run, changes) {
  const timeline = timelineWindow(run);
  renderAxis(ganttView.axis, timeline);
  renderGridlines(ganttView.gridlines, timeline);
  placeNowLine(ganttView.nowLine, timeline);
  placePhaseBands(run, timeline);
  const toolChanges = new Set(changes.filter((change) => change.type === "tool").map((change) => change.agentKey));
  for (const agent of run.agents) updateGanttAgent(agent, timeline, toolChanges);
  for (const change of changes) applyGanttChange(change);
}

/* ---------- drawer with the agent detail ---------- */

function buildDetailSection(title, fieldName, tag, className, areaClass) {
  const section = makeElement("section", `detail-section ${areaClass}`);
  const heading = makeElement("h5");
  heading.append(makeElement("span", null, title), makeField("span", null, `${fieldName}Note`));
  section.append(heading, makeField(tag, className, fieldName));
  return section;
}

function buildTimebar() {
  const timebar = makeElement("div", "timebar");
  const track = makeField("div", "timebar-track", "timebarTrack");
  track.append(makeElement("span", "timebar-queued"), makeElement("span", "timebar-run"));
  timebar.append(track, makeField("p", "timebar-caption", "timeCaption"));
  return timebar;
}

function buildDetailHead() {
  const head = makeElement("div", "detail-top");
  const titleBox = makeElement("div");
  titleBox.append(makeField("h4", "detail-label mono", "label"), makeField("p", "muted small", "where"));
  head.append(makeElement("span", "state-dot"), titleBox, makeField("span", "chip", "account"));
  return head;
}

function buildDetailBody() {
  const detail = makeElement("div", "detail");
  detail.dataset.key = "";
  const stats = makeElement("dl", "detail-stats");
  stats.append(makeStat("State", "state"), makeStat("Tokens", "tokens"), makeStat("Tool calls", "toolCalls"), makeStat("Running", "running"), makeStat("Queued", "queued"));
  detail.append(buildDetailHead(), stats, buildTimebar());
  detail.append(buildDetailSection("Prompt", "prompt", "pre", "detail-pre", "area-prompt"));
  detail.append(buildDetailSection("Tool calls", "tools", "ol", "tool-list", "area-tools"));
  detail.append(buildDetailSection("Result", "result", "pre", "detail-pre", "area-result"));
  detail.append(buildDetailSection("Run log", "logs", "ol", "log-list", "area-logs"));
  detail.append(buildDetailSection("Script log", "script", "ol", "log-list", "area-script"));
  return detail;
}

function resetDetailLists(detail, key) {
  detail.dataset.key = key;
  for (const list of detail.querySelectorAll(".tool-list, .log-list")) {
    list.replaceChildren();
    list.dataset.keys = "";
  }
}

function updateDetailBody(detail, run, key) {
  const agent = findAgent(run, key);
  if (!agent) return;
  const detailKey = `${run.runId}#${key}`;
  const animate = detail.dataset.key === detailKey && !REDUCED_MOTION.matches;
  if (detail.dataset.key !== detailKey) resetDetailLists(detail, detailKey);
  const session = sessionOfRun(run);
  const account = run.account || (session && session.account) || "";
  const shown = displayState(agent);
  const now = runNowMs(run);
  detail.dataset.state = shown;
  setField(detail, "label", agent.label);
  setField(detail, "where", `Phase ${agent.phaseIndex}: ${agent.phaseTitle || run.phases[agent.phaseIndex - 1].title}. Model ${formatModel(agent.model)}.${agent.attempt > 1 ? ` Attempt ${agent.attempt}.` : ""}`);
  setField(detail, "account", capitalize(account)).className = `chip ${accountClass(account)}`;
  setField(detail, "state", AGENT_STATE_NAMES[shown]);
  setField(detail, "tokens", formatTokens(agent.tokens));
  setField(detail, "toolCalls", String(agent.toolCalls));
  setField(detail, "running", formatMilliseconds(agentRunningMs(agent, now)));
  setField(detail, "queued", formatMilliseconds(agentQueuedMs(agent, now)));
  updatePrompt(detail, agent);
  updateResult(detail, agent, shown, animate);
  updateTimebar(detail, run, agent, now);
  syncToolList(detail.querySelector('[data-field="tools"]'), run, agent, animate);
  syncLogList(detail.querySelector('[data-field="logs"]'), run, agent, animate);
  syncScriptLog(detail, run);
  setField(detail, "toolsNote", agent.tools.length < agent.toolCalls ? `last ${agent.tools.length} of ${agent.toolCalls}` : "");
}

function updatePrompt(detail, agent) {
  const prompt = setField(detail, "prompt", agent.promptPreview || "No prompt found.");
  prompt.classList.toggle("is-empty", !agent.promptPreview);
}

function updateResult(detail, agent, shown, animate) {
  const result = setField(detail, "result", agent.resultPreview || RESULT_PLACEHOLDERS[shown] || "No result.");
  const wasEmpty = result.classList.contains("is-empty");
  result.classList.toggle("is-empty", !agent.resultPreview);
  if (animate && wasEmpty && agent.resultPreview) restartAnimation(result, "filled");
}

function updateTimebar(detail, run, agent, now) {
  const queued = agentQueuedMs(agent, now);
  const running = agentRunningMs(agent, now);
  detail.querySelector('[data-field="timebarTrack"]').style.gridTemplateColumns = `${queued}fr ${running}fr`;
  setField(detail, "timeCaption", timeCaption(run, agent, queued, running));
}

function timeCaption(run, agent, queued, running) {
  const queueText = queued >= 1000 ? ` after ${formatMilliseconds(queued)} in the queue` : "";
  if (isLimited(agent)) return `Stopped at the usage limit after ${formatMilliseconds(running)}. ${agent.limit.text}`;
  if (agent.state === "running") return `Running for ${formatMilliseconds(running)}${queueText}.`;
  if (agent.state === "done") return `Finished in ${formatMilliseconds(running)}${queueText}.`;
  if (agent.state === "failed") return `Failed after ${formatMilliseconds(running)}.`;
  if (displayState(agent) === "queued") return `Ready, in the queue for ${formatMilliseconds(queued)}. All slots are busy.`;
  const dependency = findDependency(run, agent);
  if (dependency) return `Waits for ${dependency.label}.`;
  return agent.phaseIndex > 1 ? `Waits for phase ${agent.phaseIndex - 1} to finish.` : "Not started yet.";
}

function fillKeyedList(list, entries, animate, emptyText) {
  const keys = entries.map((entry) => entry.key);
  const joined = keys.join("\n");
  if (list.dataset.keys === joined && list.children.length) return false;
  const before = new Set((list.dataset.keys || "").split("\n"));
  const hadItems = Boolean(list.dataset.keys);
  list.dataset.keys = joined;
  const items = entries.map((entry) => {
    if (animate && hadItems && !before.has(entry.key)) entry.item.classList.add("enter");
    return entry.item;
  });
  list.replaceChildren(...(items.length ? items : [makeElement("li", "empty", emptyText)]));
  return true;
}

function buildToolItem(tool, runStart) {
  const item = makeElement("li", "tool-item");
  const time = tool.at ? `+${formatMilliseconds(tool.at - runStart)}` : "";
  item.append(makeElement("span", "tool-name", tool.name || "tool"), makeElement("span", "tool-arg", tool.summary || ""), makeElement("span", "tool-time", time));
  item.title = tool.summary || "";
  return item;
}

function syncToolList(list, run, agent, animate) {
  const runStart = runStartMs(run);
  const entries = [...agent.tools].reverse().map((tool) => ({ key: toolKey(tool), item: buildToolItem(tool, runStart) }));
  fillKeyedList(list, entries, animate, "No tool calls yet.");
  const items = list.querySelectorAll(".tool-item");
  items.forEach((item, position) => item.classList.toggle("current", agent.state === "running" && position === 0));
}

function buildLogItem(event, runStart, own) {
  const item = makeElement("li", own ? "log-item own" : "log-item");
  const text = event.label ? `${event.label} ${eventText(event)}` : eventText(event);
  item.append(makeElement("span", null, `+${formatMilliseconds(event.at - runStart)}`), makeElement("span", null, text));
  item.title = text;
  return item;
}

function syncLogList(list, run, agent, animate) {
  const runStart = runStartMs(run);
  const own = agentKey(agent);
  const events = runLogEvents(run).slice(-RUN_LOG_LIMIT).reverse();
  const entries = events.map((event) => ({ key: event.id, item: buildLogItem(event, runStart, event.agentKey === own) }));
  fillKeyedList(list, entries, animate, "Nothing logged yet.");
}

function syncScriptLog(detail, run) {
  const list = detail.querySelector('[data-field="script"]');
  list.parentElement.hidden = run.logs.length === 0;
  const entries = run.logs.map((line, position) => {
    const item = makeElement("li", "log-item script-line", String(line));
    item.title = String(line);
    return { key: `${position}:${line}`, item };
  });
  fillKeyedList(list, entries, false, "Nothing logged.");
}

function placeDrawer() {
  const top = Math.max(0, element("shell").getBoundingClientRect().top);
  element("wf-drawer").style.top = `${top}px`;
}

function openAgent(key) {
  const run = currentRun();
  if (!run || !findAgent(run, key)) return;
  workflows.agentId = key;
  const drawer = element("wf-drawer");
  placeDrawer();
  element("workflows-view").classList.add("drawer-open");
  drawer.setAttribute("aria-hidden", "false");
  drawer.inert = false;
  updateDetailBody(workflowParts.detail, run, key);
  markSelection();
}

function closeAgentDrawer() {
  const drawer = element("wf-drawer");
  element("workflows-view").classList.remove("drawer-open");
  drawer.setAttribute("aria-hidden", "true");
  drawer.inert = true;
  workflows.agentId = null;
  markSelection();
  if (isIdeOpen()) closeIde();
}

function markSelection() {
  for (const node of element("wf-run-body").querySelectorAll("[data-agent]")) {
    node.classList.toggle("selected", node.dataset.agent === workflows.agentId);
  }
}

/* ---------- follow the newest activity ---------- */

function agentActivityMs(agent) {
  return Math.max(lastToolAt(agent), agent.startedAt || 0, agent.endedAt || 0);
}

function newestAgent(agents) {
  let newest = null;
  for (const agent of agents) {
    if (agentActivityMs(agent) === 0) continue;
    if (!newest || agentActivityMs(agent) > agentActivityMs(newest)) newest = agent;
  }
  return newest;
}

// The running agent with the newest tool call; when none runs, the agent that changed last.
function followTarget(run) {
  const running = run.agents.filter((agent) => agent.state === "running");
  const agent = newestAgent(running) || newestAgent(run.agents);
  return agent ? agentKey(agent) : null;
}

function isFullyVisibleIn(node, container) {
  const box = node.getBoundingClientRect();
  const frame = container.getBoundingClientRect();
  return box.top >= frame.top - EDGE_TOLERANCE_PX && box.bottom <= frame.bottom + EDGE_TOLERANCE_PX;
}

function centerHorizontally(node, scroller) {
  const box = node.getBoundingClientRect();
  const frame = scroller.getBoundingClientRect();
  const offset = box.left + box.width / 2 - (frame.left + frame.width / 2);
  scroller.scrollBy({ left: offset, behavior: REDUCED_MOTION.matches ? "auto" : "smooth" });
}

function followedGraphNode(key) {
  if (workflows.view === "orbit") return { node: orbitView.nodes.get(key), scroller: element("wf-orbit-wrap").querySelector(".orbit-scroll") };
  return { node: runGraph.nodes.get(key), scroller: element("wf-dag-wrap") };
}

function followedGanttRow(key) {
  return element("wf-gantt-root").querySelector(`.gantt-label[data-agent="${CSS.escape(key)}"]`);
}

// The graph scrolls sideways to the agent. The page itself scrolls only when the agent is
// fully visible in neither the graph nor the timeline, so following does not fight the reader.
function scrollToFollowed(key) {
  const graph = followedGraphNode(key);
  if (graph.node && graph.scroller) centerHorizontally(graph.node, graph.scroller);
  const page = element("workflows-view");
  const row = followedGanttRow(key);
  const seen = [graph.node, row].some((node) => node && isFullyVisibleIn(node, page));
  const target = graph.node || row;
  if (!seen && target) target.scrollIntoView({ behavior: REDUCED_MOTION.matches ? "auto" : "smooth", block: "nearest" });
}

function applyFollow(run) {
  if (!workflows.follow) return;
  const key = followTarget(run);
  if (key === null) return;
  const isNewTarget = key !== workflows.agentId;
  if (isNewTarget) openAgent(key);
  if (isNewTarget || key !== workflows.followedKey) scrollToFollowed(key);
  workflows.followedKey = key;
}

function syncFollowButton() {
  element("wf-follow").setAttribute("aria-pressed", String(workflows.follow));
}

function setFollow(isOn) {
  workflows.follow = isOn;
  workflows.followedKey = null;
  syncFollowButton();
  saveWorkflowChoices();
  const run = currentRun();
  if (isOn && run) applyFollow(run);
}

/* ---------- view switch and input ---------- */

function setWorkflowView(view) {
  workflows.view = view === "orbit" ? "orbit" : "columns";
  element("wf-dag-wrap").hidden = workflows.view !== "columns";
  element("wf-orbit-wrap").hidden = workflows.view !== "orbit";
  for (const button of element("wf-view-switch").querySelectorAll("button")) {
    button.setAttribute("aria-selected", String(button.dataset.view === workflows.view));
  }
  hidePopover();
  layoutDagEdges();
}

function chooseWorkflowView(view) {
  setWorkflowView(view);
  saveWorkflowChoices();
}

// Choosing an agent or closing the drawer by hand ends following: the reader took over.
function openAgentByHand(key) {
  if (workflows.follow && key !== workflows.agentId) setFollow(false);
  openAgent(key);
}

function closeAgentDrawerByHand() {
  if (workflows.follow) setFollow(false);
  closeAgentDrawer();
}

function handleWorkflowClick(event) {
  const target = event.target.closest("[data-action]");
  if (!target) return;
  const action = target.dataset.action;
  if (action === "open-agent") openAgentByHand(target.dataset.agent);
  else if (action === "close-detail") closeAgentDrawerByHand();
  else if (action === "open-ide") openIde();
  else if (action === "toggle-follow") setFollow(!workflows.follow);
  else if (action === "toggle-newest-first") setNewestFirst(!workflows.newestFirst);
  else if (action === "pick-run") focusRun(target.dataset.run);
  else if (action === "set-view") chooseWorkflowView(target.dataset.view);
}

// Runs before the page-wide key handler, so Escape closes the IDE view or the drawer and nothing else.
// With the drawer open, i opens the IDE view of its agent.
function handleWorkflowKeys(event) {
  if (!isWorkflowsShown()) return;
  if (handleIdeKeys(event)) {
    event.stopPropagation();
    return;
  }
  if (event.key === "i" && workflows.agentId !== null && !isTyping(event) && !event.ctrlKey && !event.metaKey && !event.altKey) {
    event.stopPropagation();
    openIde();
    return;
  }
  if (event.key === "Escape" && workflows.agentId !== null) {
    event.stopPropagation();
    closeAgentDrawerByHand();
    return;
  }
  if (event.key !== "Enter" && event.key !== " ") return;
  const target = event.target.closest && event.target.closest('[role="button"][data-action="open-agent"]');
  if (!target) return;
  event.preventDefault();
  event.stopPropagation();
  openAgentByHand(target.dataset.agent);
}

function onWorkflowSearch() {
  if (isWorkflowsShown()) updateSessionCards();
}

function onWorkflowResize() {
  if (workflows.agentId !== null) placeDrawer();
}

function wireWorkflowEvents() {
  element("workflows-view").addEventListener("click", handleWorkflowClick);
  element("wf-card-grid").addEventListener("click", onCardGridClick);
  element("wf-account-filter").addEventListener("click", onAccountFilterClick);
  element("wf-hide-idle").addEventListener("click", onHideIdleClick);
  element("wf-clear").addEventListener("click", onClearClick);
  element("wf-watch").addEventListener("click", onWatchClick);
  element("search").addEventListener("input", onWorkflowSearch);
  window.addEventListener("keydown", handleWorkflowKeys, true);
  window.addEventListener("resize", onWorkflowResize);
  const orbitRoot = element("wf-orbit-root");
  orbitRoot.addEventListener("mouseover", handleOrbitPointer);
  orbitRoot.addEventListener("mouseleave", hidePopover);
  orbitRoot.addEventListener("focusin", handleOrbitPointer);
  orbitRoot.addEventListener("focusout", hidePopover);
  new ResizeObserver(layoutDagEdges).observe(element("wf-dag-root"));
  new MutationObserver(syncWorkflowPolling).observe(element("workflows-view"), { attributes: true, attributeFilter: ["hidden"] });
}

function startWorkflows() {
  restoreWorkflowChoices();
  element("wf-graph-legend").append(buildLegend(["pending", "queued", "running", "limited", "done", "failed"]));
  element("wf-gantt-legend").append(buildLegend(["queued", "running", "done", "failed"]));
  workflowParts.detail = buildDetailBody();
  element("wf-drawer-body").append(workflowParts.detail);
  wireWorkflowEvents();
  setWorkflowView(workflows.view);
  syncFollowButton();
  syncNewestFirstButton();
  syncWorkflowPolling();
}

startWorkflows();
