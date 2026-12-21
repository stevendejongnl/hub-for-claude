/* IDE view of one workflow agent: its file changes in an editor, its commands in a terminal.

   The page asks /api/workflows/activity for the full tool calls of the agent in the drawer, and
   replays them in order: a Read shows the lines it read, a Write the whole file, an Edit its patch,
   a Bash call its command and output. The view follows the newest call, or replays an older one
   when the reader picks it. Uses helpers of app.js and workflows.js. */

const IDE_POLL_MS = 1500;
const IDE_STORAGE_KEY = "hub-for-claude-ide";
const IDE_TERMINAL_EVENTS = 80;
const IDE_ANIMATED_LINES = 40;
const IDE_LINE_STAGGER_MS = 22;
const IDE_TOOL_OUTPUT_LINES = 30;
const IDE_ERROR_LINE = /\b(FAILED|FAIL|ERROR|Error|error:|Traceback|panic|fatal)\b|^E\s/;
const IDE_GOOD_LINE = /\b(\d+ passed|passed|PASS|OK|ok)\b/;

const ide = {
  open: false,
  generation: 0,
  timer: null,
  clock: null,
  cache: new Map(),
  key: null,
  position: null,
  viewPath: null,
  hidden: new Set(),
  shownKey: "",
  callKey: "",
  parts: {},
};

/* ---------- syntax highlight: strings, comments, numbers and keywords per language family ---------- */

const IDE_KEYWORDS = {
  python: "and as assert async await break class continue def del elif else except False finally for from global if import in is lambda None nonlocal not or pass raise return True try while with yield self print",
  javascript: "async await break case catch class const continue default delete do else export extends false finally for function if import in instanceof let new null of return super switch this throw true try typeof undefined var void while yield interface type enum implements",
  shell: "if then else elif fi for while do done case esac function in return export local echo cd exit set unset source",
  sql: "select from where and or not insert into values update set delete create table index join left right inner outer on group by order having limit as null is distinct count",
};
const IDE_LANGUAGES = {
  py: "python", python: "python", js: "javascript", mjs: "javascript", cjs: "javascript", ts: "javascript", tsx: "javascript", jsx: "javascript", javascript: "javascript",
  sh: "shell", bash: "shell", zsh: "shell", shell: "shell", sql: "sql",
};
const IDE_COMMENT = { python: "#", shell: "#", javascript: "//", sql: "--" };
const ideTokenCache = new Map();

function languageFamily(language) {
  return IDE_LANGUAGES[String(language || "").toLowerCase()] || "";
}

function tokenPattern(family) {
  if (ideTokenCache.has(family)) return ideTokenCache.get(family);
  const comment = IDE_COMMENT[family] ? `(${IDE_COMMENT[family].replace(/[/]/g, "\\/")}.*$)` : "(\\0^)";
  const words = (IDE_KEYWORDS[family] || "").split(" ").filter(Boolean).join("|") || "\\0^";
  const flags = family === "sql" ? "gi" : "g";
  const pattern = new RegExp(`${comment}|("(?:[^"\\\\]|\\\\.)*"|'(?:[^'\\\\]|\\\\.)*'|\`(?:[^\`\\\\]|\\\\.)*\`)|(@[A-Za-z_]\\w*)|\\b(${words})\\b|\\b(\\d+(?:\\.\\d+)?)\\b`, flags);
  ideTokenCache.set(family, pattern);
  return pattern;
}

const IDE_TOKEN_CLASSES = ["", "syn-comment", "syn-string", "syn-decorator", "syn-keyword", "syn-number"];

function appendHighlighted(node, text, family) {
  if (!family) {
    node.textContent = text;
    return;
  }
  let last = 0;
  for (const match of text.matchAll(tokenPattern(family))) {
    if (match.index > last) node.append(document.createTextNode(text.slice(last, match.index)));
    const group = match.findIndex((value, index) => index > 0 && value !== undefined);
    node.append(makeElement("span", IDE_TOKEN_CLASSES[group], match[0]));
    last = match.index + match[0].length;
  }
  if (last < text.length) node.append(document.createTextNode(text.slice(last)));
}

/* ---------- which agent, and fetching its calls ---------- */

// A click on the agent board opens a run that is not in focus: the agents of a session, or a workflow run.
function ideRun() {
  if (workflows.ideRunId !== null && workflows.snapshot) return workflows.snapshot.runs[workflows.ideRunId] || null;
  return currentRun();
}

function ideAgentKey() {
  const run = ideRun();
  if (!run || workflows.agentId === null) return null;
  return `${run.runId}#${workflows.agentId}`;
}

function ideTarget() {
  const run = ideRun();
  if (!run || workflows.agentId === null) return null;
  const agent = findAgent(run, workflows.agentId);
  if (!agent) return null;
  return { run, agent, key: `${run.runId}#${workflows.agentId}` };
}

function ideCacheFor(key) {
  if (!ide.cache.has(key)) ide.cache.set(key, { events: [], since: 0, dropped: 0, total: 0, problem: "" });
  return ide.cache.get(key);
}

// The next poll starts at the first call without a result, so its result arrives when it is written.
function nextSince(entry) {
  const pending = entry.events.find((event) => !event.done);
  return pending ? pending.seq : entry.total;
}

function mergeEvents(entry, answer) {
  const bySeq = new Map(entry.events.map((event) => [event.seq, event]));
  for (const event of answer.events) bySeq.set(event.seq, event);
  entry.events = [...bySeq.values()].filter((event) => event.seq >= answer.dropped).sort((left, right) => left.seq - right.seq);
  entry.dropped = answer.dropped;
  entry.total = answer.total;
  entry.since = nextSince(entry);
}

function activityPath(target, since) {
  const query = new URLSearchParams({ account: target.run.account || "", session: target.run.sessionId || "", run: target.agent.transcriptRun || target.run.runId, agent: target.agent.agentId || "", since: String(since) });
  return `/api/workflows/activity?${query}`;
}

async function fetchActivity(generation) {
  const target = ideTarget();
  if (!target) return;
  const entry = ideCacheFor(target.key);
  if (!target.agent.agentId) {
    entry.problem = "This agent has no transcript, so there are no tool calls to show.";
    return;
  }
  try {
    const answer = await api(activityPath(target, entry.since));
    if (generation !== ide.generation) return;
    entry.problem = "";
    mergeEvents(entry, answer);
  } catch (problem) {
    entry.problem = `Hub for Claude could not read the tool calls: ${problem.message}`;
  }
}

async function pollActivity(generation) {
  if (generation !== ide.generation) return;
  if (!document.hidden && isWorkflowsShown()) {
    await fetchActivity(generation);
    if (generation !== ide.generation) return;
    renderIde();
  }
  ide.timer = setTimeout(pollActivity, IDE_POLL_MS, generation);
}

function restartActivityPolling() {
  ide.generation += 1;
  clearTimeout(ide.timer);
  if (ide.open) pollActivity(ide.generation);
}

/* ---------- replaying the calls into files and a terminal ---------- */

function relativePath(path, cwd) {
  if (cwd && path.startsWith(`${cwd}/`)) return path.slice(cwd.length + 1);
  return path;
}

function fileExtension(path) {
  const name = path.split("/").pop();
  return name.includes(".") ? name.split(".").pop() : "";
}

function emptyWorkspace() {
  return { files: new Map(), order: [], terminal: [], heredocs: 0, active: null };
}

function touchFile(workspace, path, flag, language) {
  if (!workspace.files.has(path)) {
    workspace.files.set(path, { path, lines: [], flag, language: language || fileExtension(path) });
    workspace.order.push(path);
  }
  const file = workspace.files.get(path);
  if (file.flag === "R" && flag !== "R") file.flag = flag;
  workspace.active = path;
  return file;
}

function placeLines(file, start, texts, mark) {
  texts.forEach((text, offset) => {
    file.lines[start - 1 + offset] = { text, mark };
  });
}

function replayRead(workspace, event) {
  const file = touchFile(workspace, event.path, "R", event.language);
  if (event.content) placeLines(file, event.startLine || 1, event.content.split("\n"), "");
}

function replayWrite(workspace, event) {
  const known = workspace.files.has(event.path);
  const file = touchFile(workspace, event.path, known ? "M" : "A", event.language);
  file.lines = [];
  placeLines(file, 1, event.content.split("\n"), known ? "mod" : "add");
}

function hunkCounts(hunk) {
  const oldLines = hunk.lines.filter((line) => line[0] !== "+").map((line) => line.slice(1));
  const newLines = hunk.lines.filter((line) => line[0] !== "-").map((line) => line.slice(1));
  return { oldLines, newLines };
}

function findBlock(file, oldLines) {
  if (oldLines.length === 0) return -1;
  for (let index = 0; index < file.lines.length; index++) {
    if (oldLines.every((text, offset) => file.lines[index + offset] && file.lines[index + offset].text === text)) return index + 1;
  }
  return -1;
}

// A hunk with line numbers lands there. One without (an Edit with no result yet) lands where its old text is found.
function hunkStart(file, hunk, oldLines) {
  if (hunk.newStart) return hunk.newStart;
  return findBlock(file, oldLines);
}

function applyHunk(file, hunk) {
  const { oldLines, newLines } = hunkCounts(hunk);
  const start = hunkStart(file, hunk, oldLines);
  hunk.placedAt = start;
  if (start < 1) return;
  const marks = hunk.lines.filter((line) => line[0] !== "-").map((line) => (line[0] === "+" ? "mod" : null));
  const replaced = newLines.map((text, offset) => ({ text, mark: marks[offset] || (file.lines[start - 1 + offset] || {}).mark || "" }));
  while (file.lines.length < start - 1) file.lines.push(undefined);
  file.lines.splice(start - 1, oldLines.length, ...replaced);
}

function replayEdit(workspace, event) {
  const file = touchFile(workspace, event.path, "M", fileExtension(event.path));
  for (const hunk of event.hunks) applyHunk(file, hunk);
}

function replayHeredoc(workspace, event) {
  const written = event.changes.find((change) => change.source === "heredoc");
  if (event.heredoc.target && written) {
    event.heredocName = written.path;
    return;
  }
  workspace.heredocs += 1;
  const name = `heredoc-${workspace.heredocs}${event.heredoc.language ? `.${event.heredoc.language}` : ""}`;
  const file = touchFile(workspace, name, "S", event.heredoc.language);
  file.lines = [];
  placeLines(file, 1, event.heredoc.body.split("\n"), "add");
  event.heredocName = name;
}

function replayCommand(workspace, event) {
  if (event.heredoc) replayHeredoc(workspace, event);
  for (const change of event.changes) replayChange(workspace, change);
  workspace.terminal.push(event);
}

/* ---------- file changes made by a shell command: cat > file, sed -i, a Python replace script ---------- */

function replayChange(workspace, change) {
  const known = workspace.files.has(change.path);
  const file = touchFile(workspace, change.path, known ? "M" : "A", fileExtension(change.path));
  const replay = IDE_CHANGE_REPLAYERS[change.type];
  if (replay) replay(file, change, known);
}

function replayChangedText(file, change, known) {
  file.lines = [];
  placeLines(file, 1, change.content.split("\n"), known ? "mod" : "add");
}

function replayAppend(file, change) {
  const start = file.lines.length + 1;
  const lines = change.content.split("\n");
  change.hunks.push({ lines: lines.map((text) => `+${text}`), newStart: start });
  applyHunk(file, change.hunks[0]);
}

// The text of the known lines, with the newline that ends a file; a line that was not read is a character no search text holds.
function knownText(file) {
  return `${Array.from({ length: file.lines.length }, (unused, index) => (file.lines[index] ? file.lines[index].text : "\u0000")).join("\n")}\n`;
}

function withoutLastNewline(pair) {
  if (!pair.old.endsWith("\n") || !pair.new.endsWith("\n")) return pair;
  return { old: pair.old.slice(0, -1), new: pair.new.slice(0, -1) };
}

// One replace pair as a hunk: the whole lines that hold the old text, then the same lines with the new text.
function pairHunk(file, original) {
  const pair = withoutLastNewline(original);
  const text = knownText(file);
  const at = file.lines.length > 0 ? text.indexOf(pair.old) : -1;
  if (at === -1 || pair.old === "") {
    return { lines: [...pair.old.split("\n").map((line) => `-${line}`), ...pair.new.split("\n").map((line) => `+${line}`)] };
  }
  const lineStart = text.lastIndexOf("\n", at - 1) + 1;
  const endAt = text.indexOf("\n", at + pair.old.length);
  const lineEnd = endAt === -1 ? text.length - 1 : endAt;
  const before = text.slice(lineStart, lineEnd).split("\n");
  const after = (text.slice(lineStart, at) + pair.new + text.slice(at + pair.old.length, lineEnd)).split("\n");
  return trimmedHunk(before, after, text.slice(0, lineStart).split("\n").length);
}

// Lines that are the same before and after the change are context: they stay out of the hunk.
function trimmedHunk(before, after, start) {
  let head = 0;
  while (head < before.length && head < after.length && before[head] === after[head]) head += 1;
  let tail = 0;
  while (tail < before.length - head && tail < after.length - head && before[before.length - 1 - tail] === after[after.length - 1 - tail]) tail += 1;
  const removed = before.slice(head, before.length - tail);
  const added = after.slice(head, after.length - tail);
  return { lines: [...removed.map((line) => `-${line}`), ...added.map((line) => `+${line}`)], newStart: start + head };
}

function replayReplace(file, change) {
  for (const pair of change.pairs) {
    const hunk = pairHunk(file, pair);
    change.hunks.push(hunk);
    if (hunk.newStart) applyHunk(file, hunk);
  }
}

function sedExpressions(change) {
  const expressions = [];
  for (const rule of change.rules) {
    try {
      expressions.push({ pattern: new RegExp(rule.find, rule.flags), replace: rule.replace });
    } catch (error) {
      change.partial = true;
    }
  }
  return expressions;
}

// sed runs its rules on every line; each changed line becomes a hunk. Lines that were not read cannot be shown.
function replaySed(file, change) {
  const expressions = sedExpressions(change);
  if (file.lines.length === 0 && change.rules.length > 0) change.unread = true;
  let shift = 0;
  file.lines.slice().forEach((line, index) => {
    if (!line) return;
    const result = expressions.reduce((text, expression) => text.replace(expression.pattern, expression.replace), line.text);
    if (result === line.text) return;
    const hunk = { lines: [`-${line.text}`, ...result.split("\n").map((text) => `+${text}`)], newStart: index + 1 + shift };
    change.hunks.push(hunk);
    applyHunk(file, hunk);
    shift += result.split("\n").length - 1;
  });
}

const IDE_CHANGE_REPLAYERS = { write: replayChangedText, append: replayAppend, replace: replayReplace, sed: replaySed };

function relativeChange(change, cwd) {
  return { ...change, path: relativePath(change.path, cwd), hunks: [] };
}

// The hunks the current call made in this file: those of an Edit, or those of the file changes of a command.
function currentHunks(current, path) {
  if (!current) return [];
  if (current.kind === "edit" && current.path === path) return current.hunks;
  return (current.changes || []).filter((change) => change.path === path).flatMap((change) => change.hunks);
}

function currentChange(current, path) {
  return current && current.kind === "command" ? (current.changes || []).find((change) => change.path === path) : null;
}

const IDE_REPLAYERS = { read: replayRead, write: replayWrite, edit: replayEdit, command: replayCommand };

function replayEvents(events, cwd, upTo) {
  const workspace = emptyWorkspace();
  for (const original of events.slice(0, upTo + 1)) {
    const event = {
      ...original,
      path: relativePath(original.path || "", cwd),
      hunks: (original.hunks || []).map((hunk) => ({ ...hunk })),
      changes: (original.changes || []).map((change) => relativeChange(change, cwd)),
    };
    const replay = IDE_REPLAYERS[event.kind];
    if (replay) replay(workspace, event);
    else workspace.terminal.push(event);
    workspace.current = event;
  }
  workspace.terminal = workspace.terminal.slice(-IDE_TERMINAL_EVENTS);
  return workspace;
}

/* ---------- position: live or a replayed call ---------- */

function currentIndex(events) {
  if (ide.position === null) return events.length - 1;
  const index = events.findIndex((event) => event.seq === ide.position);
  return index === -1 ? events.length - 1 : index;
}

function jumpTo(seq) {
  ide.position = seq;
  ide.viewPath = null;
  renderIde();
}

function goLive() {
  ide.position = null;
  ide.viewPath = null;
  renderIde();
}

// Show another file in the editor. The replay position stays; a step, a jump or Live shows the file of the call again.
function viewFile(path) {
  ide.viewPath = path;
  renderIde();
}

function followCall() {
  ide.viewPath = null;
  renderIde();
}

function stepBy(events, step) {
  if (events.length === 0) return;
  const index = Math.min(Math.max(currentIndex(events) + step, 0), events.length - 1);
  if (index === events.length - 1) goLive();
  else jumpTo(events[index].seq);
}

/* ---------- building the frame ---------- */

function ideButton(className, action, text, title) {
  const button = makeElement("button", className, text);
  button.type = "button";
  button.dataset.ideAction = action;
  if (title) button.title = title;
  return button;
}

function idePane(areaClass, title, bodyTag, bodyClass) {
  const pane = makeElement("section", `ide-pane ${areaClass}`);
  const head = makeElement("div", "ide-pane-title");
  head.append(makeElement("span", null, title), makeElement("span", "ide-pane-info mono"));
  const body = makeElement(bodyTag, bodyClass);
  pane.append(head, body);
  return { pane, head, info: head.lastElementChild, body };
}

function ideRail(name, label, arrow) {
  const rail = ideButton("ide-rail", `toggle-${name}`, "", `Show ${label.toLowerCase()} (${name === "tree" ? "[" : "]"})`);
  rail.append(makeElement("span", "ide-rail-arrow", arrow), makeElement("span", "ide-rail-count"), makeElement("span", "ide-rail-label", label));
  return rail;
}

function buildIdeHeader() {
  const header = makeElement("header", "ide-head");
  const title = makeElement("div", "ide-title");
  title.append(makeElement("span", "state-dot"), makeElement("h2", "mono"), makeElement("span", "muted small ide-where"));
  const tools = makeElement("div", "ide-head-tools");
  tools.append(
    makeElement("span", "ide-mode"),
    ideButton("ghost", "toggle-tree", "Files", "Show or hide the files touched ( [ )"),
    ideButton("ghost", "toggle-feed", "Tool calls", "Show or hide the tool calls ( ] )"),
    ideButton("", "close", "Close", "Back to the run (Esc)"),
  );
  header.append(title, tools);
  return header;
}

function buildIdeFrame() {
  const root = element("wf-ide");
  const tree = idePane("ide-area-tree", "Files touched", "div", "ide-tree");
  tree.pane.prepend(ideRail("tree", "Files touched", ">"));
  tree.head.append(ideButton("ide-collapse", "toggle-tree", "<", "Hide files touched ( [ )"));
  const editor = idePane("ide-area-editor", "Editor", "div", "ide-editor");
  const tabs = makeElement("div", "ide-tabs");
  editor.pane.insertBefore(tabs, editor.body);
  const terminal = idePane("ide-area-terminal", "Terminal", "div", "ide-terminal");
  const feed = idePane("ide-area-feed", "Tool calls, newest first", "ol", "ide-feed");
  feed.pane.prepend(ideRail("feed", "Tool calls", "<"));
  feed.head.append(ideButton("ide-collapse", "toggle-feed", ">", "Hide tool calls ( ] )"));
  const scrub = makeElement("div", "ide-scrub");
  const workspace = makeElement("div", "ide-workspace");
  workspace.append(tree.pane, editor.pane, terminal.pane, feed.pane, scrub);
  const problem = makeElement("p", "wf-problems ide-problem");
  root.replaceChildren(buildIdeHeader(), problem, workspace);
  ide.parts = { root, workspace, tree, editor, tabs, terminal, feed, scrub, problem };
}

/* ---------- rendering ---------- */

function renderIdeHeader(target, workspace, entry) {
  const header = ide.parts.root.querySelector(".ide-head");
  header.querySelector(".ide-title").dataset.state = displayState(target.agent);
  setText(header.querySelector("h2"), target.agent.label || workflows.agentId);
  const phase = target.agent.phaseTitle ? `Phase ${target.agent.phaseIndex}: ${target.agent.phaseTitle}` : "";
  const following = workflows.follow ? "Following the newest agent" : "";
  setText(header.querySelector(".ide-where"), [AGENT_STATE_NAMES[displayState(target.agent)], phase, `${pluralize(entry.total, "tool call")}`, following].filter(Boolean).join(", "));
  const mode = header.querySelector(".ide-mode");
  const live = ide.position === null;
  mode.className = `ide-mode ${live ? "is-live" : "is-replay"}`;
  mode.replaceChildren();
  if (live) mode.append(makeElement("span", "ide-live-dot"), document.createTextNode(isLiveRun(target.run) && target.agent.state === "running" ? "Live" : "Latest"));
  else mode.append(ideButton("ghost small", "live", "Replay: back to latest", "Show the newest call (End)"));
  for (const name of ["tree", "feed"]) {
    const button = header.querySelector(`[data-ide-action="toggle-${name}"].ghost`);
    button.setAttribute("aria-pressed", String(!ide.hidden.has(name)));
  }
  ide.parts.workspace.classList.toggle("hide-tree", ide.hidden.has("tree"));
  ide.parts.workspace.classList.toggle("hide-feed", ide.hidden.has("feed"));
  ide.parts.tree.pane.querySelector(".ide-rail-count").textContent = String(workspace.order.length);
  ide.parts.feed.pane.querySelector(".ide-rail-count").textContent = String(entry.total);
}

function renderTree(workspace) {
  const groups = new Map();
  for (const path of workspace.order) {
    const folder = path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : workspace.files.get(path).flag === "S" ? "(scratch)" : ".";
    if (!groups.has(folder)) groups.set(folder, []);
    groups.get(folder).push(path);
  }
  const nodes = [];
  for (const [folder, paths] of groups) {
    nodes.push(makeElement("div", "ide-tree-folder mono", `${folder}/`));
    for (const path of paths) nodes.push(treeFile(workspace, path));
  }
  if (nodes.length === 0) nodes.push(makeElement("p", "muted small ide-empty-line", "No files touched yet."));
  nodes.push(treeLegend());
  ide.parts.tree.body.replaceChildren(...nodes);
}

function fileClasses(workspace, path) {
  if (path === workspace.active) return " is-active";
  return path === workspace.callPath ? " is-current" : "";
}

function fileButton(workspace, path, className) {
  const file = workspace.files.get(path);
  const button = makeElement("button", `${className} mono${fileClasses(workspace, path)}`);
  button.type = "button";
  button.dataset.ideAction = "view-file";
  button.dataset.path = path;
  button.title = path === workspace.callPath ? `${path} (the file of this call)` : `${path} (click to view)`;
  button.append(makeElement("span", null, path.split("/").pop()), makeElement("span", `ide-flag flag-${file.flag}`, file.flag));
  return button;
}

function treeFile(workspace, path) {
  return fileButton(workspace, path, "ide-tree-file");
}

function treeLegend() {
  const legend = makeElement("div", "ide-legend small muted");
  for (const [flag, text] of [["R", "read"], ["M", "modified"], ["A", "added"], ["S", "heredoc scratch"]]) {
    const item = makeElement("span");
    item.append(makeElement("b", `ide-flag flag-${flag}`, flag), document.createTextNode(` ${text}`));
    legend.append(item);
  }
  return legend;
}

function renderTabs(workspace) {
  const tabs = workspace.order.map((path) => fileButton(workspace, path, "ide-tab"));
  ide.parts.tabs.replaceChildren(...tabs);
}

function editorRow(number, text, kind, family) {
  const row = makeElement("div", `ide-row ${kind}`);
  const code = makeElement("span", "ide-code");
  appendHighlighted(code, text, family);
  row.append(makeElement("span", "ide-sign"), makeElement("span", "ide-number", number === null ? "" : String(number)), code);
  return row;
}

function gapRow(from, to) {
  const row = makeElement("div", "ide-row ide-gap");
  row.append(makeElement("span", "ide-sign"), makeElement("span", "ide-number", "..."), makeElement("span", "ide-code", from === to ? `line ${from} not read` : `lines ${from} to ${to} not read`));
  return row;
}

// Rows of the file as it is now, with the patch of the current Edit shown in place: removed lines in red above the new ones.
function fileRows(file, current, family) {
  const rows = [];
  const hunks = currentHunks(current, file.path).filter((hunk) => hunk.placedAt > 0 && hunk.lines.length > 0);
  const shown = new Set();
  let number = 1;
  let gapFrom = null;
  const flushGap = () => {
    if (gapFrom !== null) rows.push(gapRow(gapFrom, number - 1));
    gapFrom = null;
  };
  while (number <= file.lines.length) {
    // A hunk that only removes lines ends on the line it starts on: each hunk is shown once.
    const hunk = hunks.find((candidate) => candidate.placedAt === number && !shown.has(candidate));
    if (hunk) {
      flushGap();
      shown.add(hunk);
      number = appendHunkRows(rows, hunk, number, family);
      continue;
    }
    const line = file.lines[number - 1];
    if (!line) {
      if (gapFrom === null) gapFrom = number;
    } else {
      flushGap();
      rows.push(editorRow(number, line.text, line.mark ? `is-${line.mark}` : "", family));
    }
    number += 1;
  }
  flushGap();
  return rows;
}

function appendHunkRows(rows, hunk, start, family) {
  let number = start;
  for (const line of hunk.lines) {
    const text = line.slice(1);
    if (line[0] === "-") rows.push(editorRow(null, text, "is-removed", family));
    else rows.push(editorRow(number++, text, line[0] === "+" ? "is-added" : "", family));
  }
  return number;
}

// A change whose place in the file is not known (the file was never read): only the patch is shown.
function patchOnlyRows(hunks, family) {
  const rows = [makeElement("p", "muted small ide-note", "The agent changed a part of this file it did not read here, so only the change is shown.")];
  for (const hunk of hunks) {
    for (const line of hunk.lines) rows.push(editorRow(null, line.slice(1), line[0] === "-" ? "is-removed" : line[0] === "+" ? "is-added" : "", family));
  }
  return rows;
}

function sedRuleText(rule) {
  return `s/${rule.find}/${rule.replace}/${rule.flags}`;
}

function changeNotes(change) {
  const notes = [];
  if (change && change.unread) notes.push(`sed changed this file, but its lines were not read here. Rules: ${change.rules.map(sedRuleText).join("  ")}`);
  if (change && change.partial) notes.push("The command also changed this file in a way the IDE view cannot follow, so only a part of the change is shown.");
  if (change && change.type !== "sed" && change.type !== "replace" && change.truncated) notes.push("The new text is long, so only its first part is shown.");
  return notes.map((text) => makeElement("p", "muted small ide-note", text));
}

function editorRows(workspace, file) {
  const family = languageFamily(file.language);
  const current = workspace.current;
  const notes = changeNotes(currentChange(current, file.path));
  const hunks = currentHunks(current, file.path);
  if (hunks.some((hunk) => !(hunk.placedAt > 0))) return [...notes, ...patchOnlyRows(hunks, family)];
  if (notes.length > 0 && file.lines.length === 0) return notes;
  if (notes.length > 0) return [...notes, ...fileRows(file, current, family)];
  if (current && current.kind === "read" && current.path === file.path && current.image) return [makeElement("p", "muted ide-empty", "An image. The IDE view shows text files only.")];
  if (file.lines.length === 0) return [makeElement("p", "muted ide-empty", "No lines of this file are known yet.")];
  return fileRows(file, current, family);
}

function focusRow(workspace, rows) {
  const current = workspace.current;
  if (!current) return null;
  const changed = rows.find((row) => row.classList.contains("is-removed") || row.classList.contains("is-added"));
  if (current.kind === "edit" || current.kind === "command") return changed || (currentChange(current, workspace.active) ? rows[0] : null);
  if (current.kind === "read") return rows.find((row) => row.querySelector(".ide-number").textContent === String(current.startLine || 1));
  if (current.kind === "write") return rows[0];
  return null;
}

function animateRows(rows, isNew) {
  if (!isNew || REDUCED_MOTION.matches) return;
  const fresh = rows.filter((row) => row.classList.contains("is-added") || row.classList.contains("is-removed") || row.classList.contains("is-add"));
  fresh.slice(0, IDE_ANIMATED_LINES).forEach((row, index) => {
    row.style.animationDelay = `${index * IDE_LINE_STAGGER_MS}ms`;
    row.classList.add("is-arriving");
  });
}

function editorInfo(workspace, file) {
  const info = ide.parts.editor.info;
  info.replaceChildren(makeElement("span", "ide-info-path", file ? file.path : ""));
  if (file && workspace.callPath && file.path !== workspace.callPath) {
    info.append(ideButton("ghost small ide-follow", "follow-call", "Back to the call", `Show ${workspace.callPath} again`));
  }
}

function renderEditor(workspace, isNew) {
  const file = workspace.active ? workspace.files.get(workspace.active) : null;
  editorInfo(workspace, file);
  if (!file) {
    ide.parts.editor.body.replaceChildren(makeElement("p", "muted ide-empty", "No file opened yet. Reads, edits and writes show here."));
    return;
  }
  const rows = editorRows(workspace, file);
  ide.parts.editor.body.replaceChildren(...rows);
  animateRows(rows, isNew);
  const body = ide.parts.editor.body;
  if (workspace.active !== workspace.callPath) {
    body.scrollTop = 0;
    return;
  }
  const target = focusRow(workspace, rows);
  if (target) body.scrollTop = Math.max(0, target.offsetTop - body.clientHeight / 3);
}

function terminalLine(text, className) {
  return makeElement("div", `ide-line${className ? ` ${className}` : ""}`, text || " ");
}

function promptLine(prompt, text) {
  const line = makeElement("div", "ide-line");
  line.append(makeElement("span", "ide-prompt", prompt), makeElement("span", "ide-command", text));
  return line;
}

function outputClass(text, isError) {
  if (IDE_ERROR_LINE.test(text)) return "is-bad";
  if (!isError && IDE_GOOD_LINE.test(text)) return "is-good";
  return "";
}

function exitPill(event) {
  if (!event.done) return makeElement("div", "ide-line ide-running", `running ${formatMilliseconds(Date.now() - (event.at || Date.now()))}`);
  const seconds = event.doneAt && event.at ? `, ${formatMilliseconds(event.doneAt - event.at)}` : "";
  const bad = event.isError || (event.exitCode !== undefined && event.exitCode !== 0);
  const text = event.kind === "command" ? `exit ${event.exitCode}${seconds}` : `${bad ? "error" : "done"}${seconds}`;
  const line = makeElement("div", "ide-line");
  line.append(makeElement("span", `ide-exit ${bad ? "is-bad" : "is-good"}`, event.interrupted ? `interrupted${seconds}` : text));
  return line;
}

function commandLines(event) {
  const lines = [];
  if (event.description) lines.push(terminalLine(`# ${event.description}`, "ide-comment"));
  if (event.heredoc) {
    event.heredoc.head.split("\n").forEach((text, index) => lines.push(promptLine(index === 0 ? "$ " : "> ", text)));
    lines.push(terminalLine(`  ... ${pluralize(event.heredoc.body.split("\n").length, "line")}, shown in the editor as ${event.heredocName}`, "ide-comment"));
    lines.push(promptLine("> ", event.heredoc.marker));
    if (event.heredoc.tail) event.heredoc.tail.split("\n").forEach((text) => lines.push(promptLine("> ", text)));
  } else {
    event.command.split("\n").forEach((text, index) => lines.push(promptLine(index === 0 ? "$ " : "> ", text)));
  }
  if (event.background) lines.push(terminalLine("runs in the background; its output goes to a file", "ide-comment"));
  const changed = [...new Set((event.changes || []).map((change) => change.path))];
  if (changed.length > 0) lines.push(terminalLine(`changes ${changed.join(", ")}, shown as a diff in the editor`, "ide-comment"));
  return lines;
}

function toolLines(event) {
  const label = event.kind === "search" ? `${event.tool}  ${event.pattern}${event.path ? `  in ${event.path}` : ""}` : `${event.tool}  ${event.summary}`;
  return [terminalLine(label, "ide-tool")];
}

function outputLines(event) {
  if (!event.done || !event.output) return [];
  const texts = event.output.replace(/\n+$/, "").split("\n");
  const shown = event.kind === "command" ? texts : texts.slice(0, IDE_TOOL_OUTPUT_LINES);
  const lines = shown.map((text) => terminalLine(text, outputClass(text, event.isError)));
  if (shown.length < texts.length) lines.push(terminalLine(`... ${pluralize(texts.length - shown.length, "more line")}`, "ide-comment"));
  if (event.outputTruncated) lines.push(terminalLine("... output cut off here", "ide-comment"));
  return lines;
}

function terminalBlock(event, isNewest) {
  const block = makeElement("div", `ide-block${isNewest ? " is-newest" : ""}`);
  block.dataset.seq = String(event.seq);
  block.append(...(event.kind === "command" ? commandLines(event) : toolLines(event)), ...outputLines(event), exitPill(event));
  return block;
}

function renderIdeTerminal(workspace, isNew) {
  const events = workspace.terminal;
  const body = ide.parts.terminal.body;
  if (events.length === 0) {
    body.replaceChildren(makeElement("p", "muted ide-empty", "No commands yet."));
    return;
  }
  const newest = events[events.length - 1];
  body.replaceChildren(...events.map((event) => terminalBlock(event, event === newest)));
  if (isNew && !REDUCED_MOTION.matches) body.lastElementChild.classList.add("is-arriving");
  body.scrollTop = body.scrollHeight;
  ide.parts.terminal.info.textContent = newest.done ? "" : "running";
}

function toolBadge(tool) {
  return makeElement("span", `ide-badge tool-${tool}`, tool);
}

function feedMeta(event) {
  if (!event.done) return makeElement("span", "ide-meta is-running", "running");
  if (event.kind === "command") return makeElement("span", `ide-meta ${event.exitCode ? "is-bad" : "is-good"}`, `exit ${event.exitCode}`);
  if (event.isError) return makeElement("span", "ide-meta is-bad", "error");
  return makeElement("span", "ide-meta", event.at ? new Date(event.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }) : "");
}

// The server cuts summaries short, so a file call shows its own path, without the session folder.
function shortSummary(event, cwd) {
  if (event.path && ["read", "write", "edit"].includes(event.kind)) return relativePath(event.path, cwd);
  if (event.kind === "search") return event.pattern;
  return event.summary || event.tool;
}

function renderFeed(events, index, cwd) {
  const items = events.slice(0, index + 1).reverse().map((event) => {
    const item = makeElement("li", `ide-feed-item${event === events[index] ? " is-current" : ""}`);
    item.dataset.ideAction = "jump";
    item.dataset.seq = String(event.seq);
    item.title = event.summary;
    item.append(toolBadge(event.tool), makeElement("span", "ide-summary mono", shortSummary(event, cwd)), feedMeta(event));
    return item;
  });
  ide.parts.feed.info.textContent = events.length ? `${index + 1} of ${events.length}` : "";
  ide.parts.feed.body.replaceChildren(...items);
}

function tickState(event, current) {
  if (event === current) return "is-current";
  if (!event.done) return "is-running";
  if (event.isError || (event.kind === "command" && event.exitCode)) return "is-bad";
  return "is-done";
}

function renderScrub(events, index, entry) {
  const ticks = makeElement("div", "ide-ticks");
  for (const event of events) {
    const tick = makeElement("span", `ide-tick ${tickState(event, events[index])}`);
    tick.dataset.ideAction = "jump";
    tick.dataset.seq = String(event.seq);
    tick.title = `${event.tool}: ${event.summary}`;
    ticks.append(tick);
  }
  const count = makeElement("span", "muted mono small", events.length ? `${index + 1}/${events.length}` : "0/0");
  const hint = makeElement("span", "muted small", entry.dropped ? `the first ${entry.dropped} calls are not kept` : "Click a call to replay from there. Left and Right step.");
  const back = ideButton("ghost small", "previous", "<", "Previous call (Left)");
  const forward = ideButton("ghost small", "next", ">", "Next call (Right)");
  ide.parts.scrub.replaceChildren(back, forward, count, ticks, hint);
}

function renderProblem(entry) {
  ide.parts.problem.hidden = !entry.problem;
  setText(ide.parts.problem, entry.problem);
}

function renderIde() {
  if (!ide.open) return;
  const target = ideTarget();
  if (!target) return closeIde();
  if (target.key !== ide.key) {
    ide.key = target.key;
    ide.position = null;
    ide.viewPath = null;
    restartActivityPolling();
  }
  const entry = ideCacheFor(target.key);
  const events = entry.events;
  const index = currentIndex(events);
  const session = sessionOfRun(target.run);
  const cwd = session ? session.cwd : "";
  const workspace = replayEvents(events, cwd, index);
  workspace.callPath = workspace.active;
  if (ide.viewPath !== null && workspace.files.has(ide.viewPath)) workspace.active = ide.viewPath;
  const finished = events.slice(0, index + 1).filter((event) => event.done).length;
  const callKey = `${target.key}#${index >= 0 ? events[index].seq : -1}#${finished}`;
  const shownKey = `${callKey}#${workspace.active}`;
  const isNew = callKey !== ide.callKey;
  const changed = shownKey !== ide.shownKey;
  ide.callKey = callKey;
  ide.shownKey = shownKey;
  renderIdeHeader(target, workspace, entry);
  renderProblem(entry);
  renderScrub(events, index, entry);
  renderFeed(events, index, cwd);
  if (!changed) return;
  renderTree(workspace);
  renderTabs(workspace);
  renderEditor(workspace, isNew);
  if (isNew) renderIdeTerminal(workspace, isNew);
}

/* ---------- opening, closing and input ---------- */

function placeIde() {
  const top = Math.max(0, element("workflows-view").getBoundingClientRect().top);
  element("wf-ide").style.top = `${top}px`;
}

function openIde() {
  if (!ideTarget()) return;
  if (!ide.parts.root) buildIdeFrame();
  ide.open = true;
  ide.shownKey = "";
  ide.callKey = "";
  placeIde();
  const root = element("wf-ide");
  root.hidden = false;
  element("workflows-view").classList.add("ide-open");
  ide.clock = setInterval(renderRunningClock, 1000);
  renderIde();
}

function closeIde() {
  ide.open = false;
  ide.key = null;
  ide.generation += 1;
  clearTimeout(ide.timer);
  clearInterval(ide.clock);
  element("wf-ide").hidden = true;
  element("workflows-view").classList.remove("ide-open");
  if (workflows.ideRunId === null) return;
  workflows.ideRunId = null;
  workflows.agentId = null;
}

function isIdeOpen() {
  return ide.open;
}

function renderRunningClock() {
  for (const line of element("wf-ide").querySelectorAll(".ide-running")) {
    const block = line.closest(".ide-block");
    const event = block && ideCacheFor(ide.key).events.find((candidate) => String(candidate.seq) === block.dataset.seq);
    if (event && !event.done) line.textContent = `running ${formatMilliseconds(Date.now() - (event.at || Date.now()))}`;
  }
}

function toggleIdeSidebar(name) {
  if (ide.hidden.has(name)) ide.hidden.delete(name);
  else ide.hidden.add(name);
  localStorage.setItem(IDE_STORAGE_KEY, JSON.stringify({ hidden: [...ide.hidden] }));
  renderIde();
}

function restoreIdeChoices() {
  try {
    const saved = JSON.parse(localStorage.getItem(IDE_STORAGE_KEY) || "{}");
    ide.hidden = new Set((saved.hidden || []).filter((name) => name === "tree" || name === "feed"));
  } catch {
    ide.hidden = new Set();
  }
}

function currentEvents() {
  return ide.key ? ideCacheFor(ide.key).events : [];
}

function handleIdeClick(event) {
  const target = event.target.closest("[data-ide-action]");
  if (!target) return;
  const action = target.dataset.ideAction;
  if (action === "close") closeIde();
  else if (action === "toggle-tree") toggleIdeSidebar("tree");
  else if (action === "toggle-feed") toggleIdeSidebar("feed");
  else if (action === "live") goLive();
  else if (action === "previous") stepBy(currentEvents(), -1);
  else if (action === "next") stepBy(currentEvents(), 1);
  else if (action === "jump") jumpTo(Number(target.dataset.seq));
  else if (action === "view-file") viewFile(target.dataset.path);
  else if (action === "follow-call") followCall();
}

const IDE_KEYS = {
  "[": () => toggleIdeSidebar("tree"),
  "]": () => toggleIdeSidebar("feed"),
  ArrowLeft: () => stepBy(currentEvents(), -1),
  ArrowRight: () => stepBy(currentEvents(), 1),
  End: goLive,
};

// Returns true when the key was for the IDE view. workflows.js asks first, so Escape closes the IDE before the drawer.
function handleIdeKeys(event) {
  if (!ide.open || isTyping(event)) return false;
  if (event.key === "Escape") {
    closeIde();
    return true;
  }
  const action = IDE_KEYS[event.key];
  if (!action || event.ctrlKey || event.metaKey || event.altKey) return false;
  event.preventDefault();
  action();
  return true;
}

function startIde() {
  restoreIdeChoices();
  element("wf-ide").addEventListener("click", handleIdeClick);
  window.addEventListener("resize", () => ide.open && placeIde());
}

startIde();
