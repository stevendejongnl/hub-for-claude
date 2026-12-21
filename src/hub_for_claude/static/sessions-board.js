"use strict";

// The agent board of the Sessions tab: per selected session a tree of its agents (main, plain
// subagents, workflow runs with their phases and agents) next to a timeline. Hover a row or a
// session card to see how long it ran, its tokens by kind and an estimated price.
// Loaded after workflows.js, which calls renderBoard() and addAgentRuns() at every poll.

const BOARD_AXIS_TICKS = 4;
const BOARD_MIN_BAR_PERCENT = 0.4;
const HOVER_CARD_GAP = 14;
const AGENT_RUN_PREFIX = "agents:";

const board = { expanded: new Map(), items: new Map(), structureKey: "", hoverKey: null, hoverPoint: null };

/* ---------- formatting ---------- */

function formatPrice(dollars, priced) {
  const value = Number(dollars) || 0;
  const more = priced === false ? "+" : "";
  if (value === 0) return priced === false ? "unknown" : "$0.00";
  if (value < 0.01) return `<$0.01${more}`;
  if (value >= 100) return `~$${value.toFixed(0)}${more}`;
  return `~$${value.toFixed(2)}${more}`;
}

function formatEntrypoint(entrypoint) {
  if (entrypoint === "t3-code") return "T3";
  if (entrypoint === "cli") return "CLI";
  return entrypoint || "";
}

function formatTimeOfDay(moment) {
  return new Date(moment).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
}

function usageTotal(usage) {
  if (!usage) return 0;
  return (usage.input || 0) + (usage.cacheRead || 0) + (usage.cacheWrite5m || 0) + (usage.cacheWrite1h || 0) + (usage.output || 0);
}

/* ---------- agent runs: the main agent and plain subagents as a run the IDE view can open ---------- */

function agentRunKey(session) {
  return `${AGENT_RUN_PREFIX}${sessionKey(session)}`;
}

function isAgentRun(runId) {
  return String(runId || "").startsWith(AGENT_RUN_PREFIX);
}

function agentRunAgent(agent, index, transcriptRun) {
  return {
    ...agent,
    index,
    transcriptRun,
    phaseIndex: 1,
    phaseTitle: "",
    queuedAt: null,
    resultPreview: "",
    attempt: 1,
    label: String(agent.label || agent.agentId),
    tools: Array.isArray(agent.tools) ? agent.tools : [],
    tokens: Number(agent.tokens) || 0,
    toolCalls: Number(agent.toolCalls) || 0,
  };
}

function agentRunOf(session) {
  const agents = [];
  if (session.main) agents.push(agentRunAgent(session.main, 0, "main"));
  for (const agent of session.agents || []) agents.push(agentRunAgent(agent, agents.length, "agents"));
  return {
    runId: agentRunKey(session),
    account: session.account,
    sessionId: session.sessionId,
    status: session.status === "busy" ? "running" : "completed",
    workflowName: session.name,
    summary: "",
    phases: [{ title: "Agents", detail: "" }],
    agents,
    logs: [],
  };
}

// The runs are added after collectChanges, so they never animate the workflow views.
function addAgentRuns(snapshot) {
  for (const session of snapshot.sessions) {
    session.agents = Array.isArray(session.agents) ? session.agents : [];
    snapshot.runs[agentRunKey(session)] = agentRunOf(session);
  }
}

/* ---------- rows ---------- */

function rowFromAgent(agent, run, depth) {
  return {
    key: `${run.runId}/${agentKey(agent)}`,
    kind: "agent",
    depth,
    label: agent.label,
    model: agent.model,
    state: displayState(agent),
    background: agent.background === true,
    agents: [agent],
    runId: run.runId,
    agentKey: agentKey(agent),
    toggle: null,
  };
}

function isExpanded(key, fallback) {
  return board.expanded.has(key) ? board.expanded.get(key) : fallback;
}

function groupState(agents) {
  if (agents.some(isLimited)) return "limited";
  if (agents.some((agent) => agent.state === "running")) return "running";
  if (agents.some((agent) => agent.state === "failed")) return "failed";
  if (agents.length && agents.every(isFinishedAgent)) return "done";
  return "pending";
}

function phaseRows(run, phase, phaseIndex) {
  const agents = agentsInPhase(run, phaseIndex);
  if (!agents.length) return [];
  const key = `${run.runId}#phase${phaseIndex}`;
  const open = isExpanded(key, agents.some((agent) => agent.state === "running"));
  const head = {
    key, kind: "phase", depth: 2, label: phase.title || `Phase ${phaseIndex}`, model: "", state: groupState(agents),
    agents, runId: run.runId, toggle: open, count: `${countFinished(agents)}/${agents.length}`,
  };
  return [head, ...(open ? agents.map((agent) => rowFromAgent(agent, run, 3)) : [])];
}

function workflowRows(run) {
  const key = `${run.runId}#run`;
  const open = isExpanded(key, isLiveRun(run));
  const head = {
    key, kind: "workflow", depth: 1, label: run.workflowName, model: "", state: isLiveRun(run) ? groupState(run.agents) : run.status === "completed" ? "done" : groupState(run.agents),
    agents: run.agents, runId: run.runId, toggle: open, count: `${countFinished(run.agents)}/${run.agents.length}`,
  };
  if (!open) return [head];
  return [head, ...run.phases.flatMap((phase, index) => phaseRows(run, phase, index + 1))];
}

function sessionRows(session) {
  const agentRun = workflows.snapshot.runs[agentRunKey(session)];
  const rows = [];
  for (const agent of agentRun ? agentRun.agents : []) rows.push(rowFromAgent(agent, agentRun, agent.transcriptRun === "main" ? 0 : 1));
  for (const run of runsOfSession(session)) rows.push(...workflowRows(run));
  return rows;
}

/* ---------- time ---------- */

function rowSpan(row, now) {
  const starts = row.agents.map((agent) => agent.queuedAt || agent.startedAt).filter(Boolean);
  const ends = row.agents.map((agent) => (agent.startedAt ? agentEndMs(agent, now) : null)).filter(Boolean);
  if (!starts.length) return null;
  return { from: Math.min(...starts), to: Math.max(Math.min(...starts), ...ends) };
}

function boardWindow(session, rows, now) {
  const starts = rows.map((row) => rowSpan(row, now)).filter(Boolean).map((span) => span.from);
  if (session.startedAt) starts.push(session.startedAt);
  const from = starts.length ? Math.min(...starts) : now - 60000;
  return { from, to: Math.max(now, from + 60000) };
}

function percentOf(moment, timeline) {
  return ((moment - timeline.from) / (timeline.to - timeline.from)) * 100;
}

function rowRunMs(row, now) {
  const span = rowSpan(row, now);
  if (!span) return 0;
  if (row.kind === "agent") return agentRunningMs(row.agents[0], now);
  return span.to - span.from;
}

function rowWaitMs(row, now) {
  return row.agents.reduce((total, agent) => total + agentQueuedMs(agent, now), 0);
}

/* ---------- usage ---------- */

function sumUsage(agents) {
  const total = { input: 0, cacheRead: 0, cacheWrite: 0, output: 0, cost: 0, priced: true, toolCalls: 0, models: new Set() };
  for (const agent of agents) {
    const usage = agent.usage || {};
    total.input += usage.input || 0;
    total.cacheRead += usage.cacheRead || 0;
    total.cacheWrite += (usage.cacheWrite5m || 0) + (usage.cacheWrite1h || 0);
    total.output += usage.output || 0;
    total.cost += Number(agent.cost) || 0;
    total.priced = total.priced && agent.priced !== false;
    total.toolCalls += agent.toolCalls || 0;
    if (agent.model) total.models.add(formatModel(agent.model));
  }
  return total;
}

/* ---------- building the board ---------- */

function selectedSessions() {
  return workflows.snapshot.sessions.filter((session) => workflows.selected.has(sessionKey(session)));
}

function boardStructureKey(sessions, rowsBySession) {
  return sessions.map((session) => `${sessionKey(session)}:${rowsBySession.get(sessionKey(session)).map((row) => `${row.key}${row.toggle}`).join(",")}`).join("|");
}

function makeToggle(row) {
  if (row.toggle === null) return makeElement("span", "board-twist-space");
  const button = makeElement("button", "board-twist");
  button.type = "button";
  button.dataset.action = "board-toggle";
  button.dataset.key = row.key;
  button.setAttribute("aria-expanded", String(row.toggle));
  button.setAttribute("aria-label", row.toggle ? "Collapse" : "Expand");
  return button;
}

function rowAction(row) {
  if (row.kind === "agent") return { action: "board-open-agent", title: "Open the IDE view of this agent" };
  if (row.kind === "workflow") return { action: "board-open-run", title: "Show the graph of this run" };
  return { action: "board-toggle", title: "" };
}

function buildBoardRow(row) {
  const node = makeElement("div", `board-row is-${row.kind}`);
  const action = rowAction(row);
  node.dataset.hover = row.key;
  node.dataset.action = action.action;
  node.dataset.key = row.key;
  node.dataset.run = row.runId;
  if (row.agentKey) node.dataset.agent = row.agentKey;
  node.setAttribute("role", "button");
  node.tabIndex = 0;
  if (action.title) node.title = action.title;
  node.style.setProperty("--depth", String(row.depth));
  const name = makeElement("span", "board-name");
  name.append(makeToggle(row), makeElement("span", "state-dot"), makeElement("span", "board-label"), makeElement("span", "board-count mono"));
  const lane = makeElement("span", "board-lane");
  lane.append(makeElement("span", "board-bar is-queued"), makeElement("span", "board-bar is-run"));
  node.append(name, makeElement("span", "board-model mono"), lane);
  return node;
}

function buildAxis(timeline) {
  const axis = makeElement("div", "board-head");
  const ticks = makeElement("span", "board-axis");
  for (let tick = 0; tick < BOARD_AXIS_TICKS; tick += 1) {
    const moment = timeline.from + ((timeline.to - timeline.from) * tick) / BOARD_AXIS_TICKS;
    ticks.append(makeElement("span", null, formatTimeOfDay(moment)));
  }
  ticks.lastElementChild.dataset.now = "";
  axis.append(makeElement("span", null, "Agent"), makeElement("span", null, "Model"), ticks);
  return axis;
}

function buildSessionBoard(session, rows) {
  const block = makeElement("section", "board-session");
  block.dataset.session = sessionKey(session);
  const title = makeElement("div", "board-title");
  title.append(makeElement("span", `dot ${accountClass(session.account)}`), makeElement("strong", null, session.name || session.sessionId), makeElement("span", "board-title-meta muted"));
  title.dataset.hover = `session:${sessionKey(session)}`;
  const body = makeElement("div", "board-body");
  body.append(makeElement("div", "board-head"), ...rows.map(buildBoardRow), makeElement("span", "board-now"));
  block.append(title, body);
  return block;
}

/* ---------- updating ---------- */

function fillBoardRow(node, row, timeline, now) {
  node.dataset.state = row.state;
  node.classList.toggle("is-background", row.background === true);
  setText(node.querySelector(".board-label"), row.label);
  setText(node.querySelector(".board-count"), row.count || "");
  setText(node.querySelector(".board-model"), row.model ? formatModel(row.model) : "");
  const span = rowSpan(row, now);
  const [queued, running] = node.querySelectorAll(".board-bar");
  queued.hidden = true;
  running.hidden = !span;
  if (!span) return;
  const start = row.kind === "agent" && row.agents[0].startedAt ? row.agents[0].startedAt : span.from;
  placeBoardBar(running, start, span.to, timeline);
  if (row.kind === "agent" && row.agents[0].queuedAt && row.agents[0].startedAt) {
    queued.hidden = false;
    placeBoardBar(queued, row.agents[0].queuedAt, row.agents[0].startedAt, timeline);
  }
}

function placeBoardBar(bar, from, to, timeline) {
  const left = Math.max(0, percentOf(from, timeline));
  const width = Math.max(BOARD_MIN_BAR_PERCENT, percentOf(to, timeline) - left);
  bar.style.left = `${left.toFixed(2)}%`;
  bar.style.width = `${Math.min(100 - left, width).toFixed(2)}%`;
}

function sessionMetaText(session, now) {
  const totals = session.totals || {};
  const parts = [formatEntrypoint(session.entrypoint)];
  if (session.startedAt) parts.push(formatSpanShort(now - session.startedAt));
  const tokens = usageTotal(totals.usage);
  if (tokens) parts.push(`${formatTokens(tokens)} tok`);
  if (totals.cost) parts.push(formatPrice(totals.cost, totals.priced));
  return parts.filter(Boolean).join(" | ");
}

function updateSessionBoard(block, session, rows, now) {
  const timeline = boardWindow(session, rows, now);
  setText(block.querySelector(".board-title-meta"), sessionMetaText(session, now));
  block.querySelector(".board-head").replaceWith(buildAxis(timeline));
  const nodes = block.querySelectorAll(".board-row");
  rows.forEach((row, index) => fillBoardRow(nodes[index], row, timeline, now));
  block.querySelector(".board-now").style.left = `calc(var(--board-lane-start) + (100% - var(--board-lane-start)) * ${(percentOf(now, timeline) / 100).toFixed(4)})`;
}

function rememberItems(allSessions, rowsBySession) {
  board.items = new Map();
  for (const session of allSessions) board.items.set(`session:${sessionKey(session)}`, { kind: "session", session });
  for (const rows of rowsBySession.values()) {
    for (const row of rows) board.items.set(row.key, row);
  }
}

function renderBoard() {
  const root = element("wf-board");
  const snapshot = workflows.snapshot;
  if (!snapshot || !snapshot.sessions.length) {
    root.hidden = true;
    return hideHoverCard();
  }
  root.hidden = false;
  const sessions = selectedSessions();
  const rowsBySession = new Map(sessions.map((session) => [sessionKey(session), sessionRows(session)]));
  rememberItems(snapshot.sessions, rowsBySession);
  const list = element("wf-board-list");
  element("wf-board-empty").hidden = sessions.length > 0;
  const key = boardStructureKey(sessions, rowsBySession);
  if (key !== board.structureKey) {
    board.structureKey = key;
    list.replaceChildren(...sessions.map((session) => buildSessionBoard(session, rowsBySession.get(sessionKey(session)))));
  }
  const now = Date.now();
  for (const session of sessions) {
    const block = list.querySelector(`.board-session[data-session="${CSS.escape(sessionKey(session))}"]`);
    if (block) updateSessionBoard(block, session, rowsBySession.get(sessionKey(session)), now);
  }
  refreshHoverCard();
}

/* ---------- hover card ---------- */

function hoverRows(lines) {
  const list = makeElement("dl", "hover-list");
  for (const [term, value] of lines) {
    if (value === null) continue;
    list.append(makeElement("dt", null, term), makeElement("dd", null, value));
  }
  return list;
}

function priceNote(total) {
  const models = [...total.models];
  const base = models.length === 1 ? `API list price for ${models[0]}.` : "API list price per model.";
  const unknown = total.priced ? "" : " Some models have no known price.";
  return `${base}${unknown} Subscription use is not billed per token.`;
}

function hoverContent(item, now) {
  if (item.kind === "session") return sessionHoverContent(item.session, now);
  const total = sumUsage(item.agents);
  const waited = rowWaitMs(item, now);
  const subtitle = item.kind === "agent" ? [AGENT_STATE_NAMES[item.state] || item.state, item.background ? "background" : ""] : [pluralize(item.agents.length, "agent"), item.count ? `${item.count} done` : ""];
  return [
    makeElement("h4", null, item.label),
    makeElement("p", "hover-sub", subtitle.filter(Boolean).join(", ")),
    hoverRows([["Ran", formatMilliseconds(rowRunMs(item, now))], ["Waited", waited >= 1000 ? formatMilliseconds(waited) : null], ["Tool calls", String(total.toolCalls)]]),
    usageBlock(total),
  ];
}

function usageBlock(total) {
  if (total.input + total.cacheRead + total.cacheWrite + total.output === 0) return makeElement("p", "hover-note", "No token counts in the transcript.");
  const block = makeElement("div", "hover-usage");
  block.append(
    hoverRows([["Input", formatTokens(total.input)], ["Cache read", formatTokens(total.cacheRead)], ["Cache write", formatTokens(total.cacheWrite)], ["Output", formatTokens(total.output)]]),
    hoverRows([["Est. price", formatPrice(total.cost, total.priced)]]),
    makeElement("p", "hover-note", priceNote(total)),
  );
  block.lastElementChild.previousElementSibling.classList.add("is-total");
  return block;
}

function sessionAgents(session) {
  const agentRun = workflows.snapshot.runs[agentRunKey(session)];
  return [...(agentRun ? agentRun.agents : []), ...runsOfSession(session).flatMap((run) => run.agents)];
}

function sessionHoverContent(session, now) {
  const agents = sessionAgents(session);
  const total = sumUsage(agents);
  const runs = runsOfSession(session);
  return [
    makeElement("h4", null, session.name || session.sessionId),
    makeElement("p", "hover-sub", [session.project, formatEntrypoint(session.entrypoint)].filter(Boolean).join(", ")),
    hoverRows([
      ["Ran", session.startedAt ? formatSpanShort(now - session.startedAt) : null],
      ["Subagents", String((session.agents || []).length)],
      ["Workflows", runs.length ? String(runs.length) : null],
      ["Tool calls", String(total.toolCalls)],
    ]),
    usageBlock(total),
  ];
}

function hoverCard() {
  let card = element("wf-hovercard");
  if (card) return card;
  card = makeElement("div", "hover-card");
  card.id = "wf-hovercard";
  card.hidden = true;
  card.setAttribute("role", "tooltip");
  element("workflows-view").append(card);
  return card;
}

function placeHoverCard(card) {
  if (!board.hoverPoint) return;
  const width = card.offsetWidth;
  const height = card.offsetHeight;
  let left = board.hoverPoint.x + HOVER_CARD_GAP;
  let top = board.hoverPoint.y + HOVER_CARD_GAP;
  if (left + width > window.innerWidth - 8) left = board.hoverPoint.x - width - HOVER_CARD_GAP;
  if (top + height > window.innerHeight - 8) top = Math.max(8, window.innerHeight - height - 8);
  card.style.left = `${Math.max(8, left)}px`;
  card.style.top = `${top}px`;
}

function refreshHoverCard() {
  if (board.hoverKey === null) return;
  const item = board.items.get(board.hoverKey);
  if (!item) return hideHoverCard();
  const card = hoverCard();
  card.replaceChildren(...hoverContent(item, Date.now()));
  card.hidden = false;
  placeHoverCard(card);
}

function hideHoverCard() {
  board.hoverKey = null;
  const card = element("wf-hovercard");
  if (card) card.hidden = true;
}

function onBoardPointer(event) {
  const target = event.target.closest("[data-hover]");
  if (!target) return hideHoverCard();
  board.hoverPoint = { x: event.clientX, y: event.clientY };
  if (target.dataset.hover !== board.hoverKey) {
    board.hoverKey = target.dataset.hover;
    return refreshHoverCard();
  }
  placeHoverCard(hoverCard());
}

function onBoardFocus(event) {
  const target = event.target.closest("[data-hover]");
  if (!target) return;
  const box = target.getBoundingClientRect();
  board.hoverPoint = { x: box.left + box.width / 2, y: box.bottom };
  board.hoverKey = target.dataset.hover;
  refreshHoverCard();
}

/* ---------- clicks ---------- */

function toggleBoardRow(key) {
  const row = board.items.get(key);
  if (!row || row.toggle === null || row.toggle === undefined) return;
  board.expanded.set(key, !row.toggle);
  renderBoard();
}

function openBoardRun(runId) {
  focusRun(runId);
  element("wf-run-panel").scrollIntoView({ behavior: REDUCED_MOTION.matches ? "auto" : "smooth", block: "start" });
}

function openBoardAgent(runId, key) {
  const run = workflows.snapshot.runs[runId];
  if (!run || !findAgent(run, key)) return;
  hideHoverCard();
  closeAgentDrawer();
  workflows.ideRunId = runId;
  workflows.agentId = key;
  openIde();
}

function handleBoardClick(event) {
  const target = event.target.closest("[data-action]");
  if (!target || !target.dataset.action.startsWith("board-")) return false;
  const action = target.dataset.action;
  if (action === "board-toggle") toggleBoardRow(target.dataset.key);
  else if (action === "board-open-run") openBoardRun(target.dataset.run);
  else if (action === "board-open-agent") openBoardAgent(target.dataset.run, target.dataset.agent);
  return true;
}

function onBoardKey(event) {
  if (event.key !== "Enter" && event.key !== " ") return;
  if (!event.target.matches || !event.target.matches(".board-row")) return;
  event.preventDefault();
  handleBoardClick(event);
}

function startBoard() {
  for (const id of ["wf-board", "wf-card-grid"]) {
    const root = element(id);
    root.addEventListener("mousemove", onBoardPointer);
    root.addEventListener("mouseleave", hideHoverCard);
    root.addEventListener("focusin", onBoardFocus);
    root.addEventListener("focusout", hideHoverCard);
  }
  element("wf-board").addEventListener("keydown", onBoardKey);
}

startBoard();
