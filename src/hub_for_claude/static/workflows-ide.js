/* IDE view of one workflow agent: its file changes in an editor, its commands in a terminal.

   The page asks /api/workflows/activity for the full tool calls of the agent in the drawer, and
   replays them in order: a Read shows the lines it read, a Write the whole file, an Edit its patch,
   a Bash call its command and output. The view follows the newest call, or replays an older one
   when the reader picks it. Uses helpers of app.js and workflows.js. */

const IDE_POLL_MS = 1500;
const IDE_TERMINAL_EVENTS = 80;
const IDE_ANIMATED_LINES = 40;
const IDE_LINE_STAGGER_MS = 22;
const IDE_TOOL_OUTPUT_LINES = 30;
const IDE_ERROR_LINE = /\b(FAILED|FAIL|ERROR|Error|error:|Traceback|panic|fatal)\b|^E\s/;
const IDE_GOOD_LINE = /\b(\d+ passed|passed|PASS|OK|ok)\b/;

const ide = {
  open: false,
  agentKey: null,
  keepRun: false,
  fileFilter: "all",
  pick: null,
  composer: null,
  generation: 0,
  timer: null,
  clock: null,
  cache: new Map(),
  key: null,
  position: null,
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
/* The focused run, else the agents of the session itself: its main thread and plain subagents. */
function ideRun() {
  const run = currentRun();
  if (run) return run;
  const session = changesSession();
  return (session && workflows.snapshot.runs[agentRunKey(session)]) || null;
}

// The agent shown in the Code tab: the one picked in the list, else the first agent of the run.
function ideTarget() {
  const run = ideRun();
  if (!run || run.agents.length === 0) return null;
  const agent = (ide.agentKey !== null && findAgent(run, ide.agentKey)) || run.agents[0];
  return { run, agent, key: `${run.runId}#${agentKey(agent)}` };
}

// The session whose folder the Git changes and the comments belong to.
function codeSession() {
  const run = ideRun();
  return (run && sessionOfRun(run)) || changesSession();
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
    event.heredocWritten = true;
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

// Only a command that writes a whole file can add one. A sed or a replace on a file that was never read changes an existing file.
const CREATING_CHANGES = ["write", "append"];

function replayChange(workspace, change) {
  const known = workspace.files.has(change.path);
  const file = touchFile(workspace, change.path, known || !CREATING_CHANGES.includes(change.type) ? "M" : "A", fileExtension(change.path));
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
  ide.pick = null;
  renderIde();
}

function goLive() {
  ide.position = null;
  ide.pick = null;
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

/* ---------- rendering ---------- */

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

function editorRow(number, text, kind, family) {
  const row = makeElement("div", `ide-row ${kind}`);
  const code = makeElement("span", "ide-code");
  appendHighlighted(code, text, family);
  if (number !== null && kind !== "is-removed") row.dataset.line = String(number);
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
  if (current.kind === "read") return rows.find((row) => row.querySelector(".ide-number")?.textContent === String(current.startLine || 1));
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
    lines.push(terminalLine(`  ... ${pluralize(event.heredoc.body.split("\n").length, "line")}${event.heredocWritten ? `, written to ${event.heredocName}` : ""}`, "ide-comment"));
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


/* ---------- the Code tab: building the frame ---------- */

function codeSection(title, className) {
  const section = makeElement("section", `code-section ${className}`);
  const head = makeElement("h3", "code-section-title");
  const count = makeElement("span", "code-count");
  head.append(makeElement("span", null, title), count);
  const body = makeElement("div", "code-section-body");
  section.append(head, body);
  return { section, body, count };
}

function buildCodeHead() {
  const head = makeElement("div", "code-head");
  const agent = makeElement("select", "code-agent");
  agent.setAttribute("aria-label", "Agent");
  agent.dataset.ideSelect = "agent";
  const state = makeElement("span", "muted code-state");
  const problem = makeElement("span", "wf-problems code-problem");
  problem.hidden = true;
  const mode = makeElement("span", "ide-mode");
  head.append(agent, state, problem, mode);
  return { head, agent, state, problem, mode };
}

function buildIdeFrame() {
  const root = element("wf-ide");
  const top = buildCodeHead();
  const sections = { files: codeSection("Files", "code-files"), commands: codeSection("Commands", "code-commands"), git: codeSection("Git changes", "code-git"), comments: codeSection("Comments", "code-comments") };
  const list = makeElement("aside", "code-list");
  list.append(...Object.values(sections).map((entry) => entry.section));
  const mainTitle = makeElement("span", "code-main-title mono");
  const mainActions = makeElement("span", "code-main-actions");
  const mainBody = makeElement("div", "code-main-body");
  const mainHead = makeElement("div", "code-main-head");
  mainHead.append(mainTitle, mainActions);
  const main = makeElement("section", "code-main");
  main.append(mainHead, mainBody);
  const feedInfo = makeElement("span", "code-count");
  const feedTitle = makeElement("h3", "code-section-title");
  feedTitle.append(makeElement("span", null, "Tool calls"), feedInfo);
  const feedBody = makeElement("ol", "ide-feed");
  const feed = makeElement("aside", "code-feed");
  feed.append(feedTitle, feedBody);
  const grid = makeElement("div", "code-grid");
  grid.append(list, main, feed);
  root.replaceChildren(top.head, grid);
  ide.parts = { root, top, sections, mainTitle, mainActions, mainBody, feed: { info: feedInfo, body: feedBody } };
}

/* ---------- what the middle pane shows ---------- */

// Without a pick the pane follows the agent: the command of the current call, else its file, else the first git change.
function effectivePick(workspace, events, index) {
  if (ide.pick) return ide.pick;
  const current = index >= 0 ? events[index] : null;
  if (current && current.kind === "command") return { type: "command", seq: current.seq };
  if (workspace.callPath) return { type: "file", path: workspace.callPath };
  const files = changes.data ? changes.data.files : [];
  return files.length ? { type: "git", path: files[0].path } : null;
}

function pickKey(pick) {
  return pick ? `${pick.type}:${pick.path || pick.seq}` : "none";
}

function pickItem(type, value) {
  return type === "command" ? { type, seq: Number(value) } : { type, path: value };
}

function isPicked(pick, type, value) {
  return Boolean(pick) && pick.type === type && (type === "command" ? pick.seq === Number(value) : pick.path === value);
}

function listButton(className, action, label, picked) {
  const button = makeElement("button", `code-item ${className}`);
  button.type = "button";
  button.dataset.ideAction = action;
  button.setAttribute("aria-pressed", String(picked));
  button.append(...label);
  return button;
}

function codeFileButton(workspace, path, pick) {
  const file = workspace.files.get(path);
  const flag = makeElement("span", `ide-flag flag-${file.flag}`, file.flag);
  flag.title = { R: "read", M: "modified", A: "added", S: "scratch file from a heredoc" }[file.flag] || "";
  const button = listButton("mono", "pick-file", [makeElement("span", "code-name", fileNameOf(path)), flag], isPicked(pick, "file", path));
  button.dataset.path = path;
  button.title = path;
  return button;
}

function codeCommandButton(event, pick) {
  const bad = event.done && (event.isError || event.exitCode);
  const meta = makeElement("span", `ide-meta ${!event.done ? "is-running" : bad ? "is-bad" : "is-good"}`, !event.done ? "running" : `exit ${event.exitCode}`);
  const text = (event.command || "").split("\n")[0];
  const button = listButton("mono", "pick-command", [makeElement("span", "code-name", text), meta], isPicked(pick, "command", event.seq));
  button.dataset.seq = String(event.seq);
  button.title = event.command || "";
  return button;
}

function codeGitButton(file, pick) {
  const button = changesFileButton(file);
  button.className = `code-item chg-file`;
  button.dataset.ideAction = "pick-git";
  button.setAttribute("aria-pressed", String(isPicked(pick, "git", file.path)));
  return button;
}

function fillSection(entry, nodes, empty, count) {
  entry.body.replaceChildren(...(nodes.length ? nodes : [makeElement("p", "muted small code-empty", empty)]));
  setText(entry.count, count === null ? "" : String(count));
}

function gitSectionNodes(pick) {
  const data = changes.data;
  if (changes.error) return { nodes: [], empty: changes.error, count: null };
  if (!data) return { nodes: [], empty: "Loading.", count: null };
  if (!data.repository) return { nodes: [], empty: "This folder is not a git repository.", count: null };
  return { nodes: data.files.map((file) => codeGitButton(file, pick)), empty: "No uncommitted changes.", count: data.files.length };
}

const FILE_FILTERS = [["M", "Modified"], ["A", "Added"], ["R", "Read"]];

function fileFilterBar(workspace, paths) {
  const bar = makeElement("div", "code-filters");
  const options = [["all", "All"], ...FILE_FILTERS.filter(([flag]) => paths.some((path) => workspace.files.get(path).flag === flag))];
  for (const [value, label] of options) {
    const button = makeElement("button", "code-filter small", label);
    button.type = "button";
    button.dataset.ideAction = "file-filter";
    button.dataset.filter = value;
    button.setAttribute("aria-pressed", String(ide.fileFilter === value));
    bar.append(button);
  }
  return bar;
}

function fileListNodes(workspace, paths, pick) {
  if (paths.length === 0) return [];
  const shown = ide.fileFilter === "all" ? paths : paths.filter((path) => workspace.files.get(path).flag === ide.fileFilter);
  const buttons = shown.map((path) => codeFileButton(workspace, path, pick));
  return [fileFilterBar(workspace, paths), ...(buttons.length ? buttons : [makeElement("p", "muted small code-empty", "No files match this filter.")])];
}

function renderCodeLists(workspace, events, index, pick) {
  const sections = ide.parts.sections;
  /* Scripts that run from a heredoc are commands, not files: they stay out of this list. */
  const paths = [...workspace.order].filter((path) => workspace.files.get(path).flag !== "S").sort();
  if (ide.fileFilter !== "all" && !paths.some((path) => workspace.files.get(path).flag === ide.fileFilter)) ide.fileFilter = "all";
  fillSection(sections.files, fileListNodes(workspace, paths, pick), "No files touched yet.", paths.length);
  const commands = events.slice(0, index + 1).filter((event) => event.kind === "command").reverse();
  fillSection(sections.commands, commands.map((event) => codeCommandButton(event, pick)), "No commands yet.", commands.length);
  const git = gitSectionNodes(pick);
  fillSection(sections.git, git.nodes, git.empty, git.count);
}

function renderCodeHeadParts(target, entry) {
  const parts = ide.parts.top;
  const signature = `${target.run.runId}:${target.run.agents.map(agentKey).join("|")}`;
  if (parts.agent.dataset.signature !== signature) {
    parts.agent.dataset.signature = signature;
    parts.agent.replaceChildren(...target.run.agents.map((agent) => new Option(agent.label, agentKey(agent))));
  }
  parts.agent.value = agentKey(target.agent);
  parts.agent.hidden = target.run.agents.length < 2;
  const phase = target.agent.phaseTitle ? `Phase ${target.agent.phaseIndex}: ${target.agent.phaseTitle}` : "";
  const label = target.run.agents.length < 2 ? [target.agent.label] : [];
  setText(parts.state, [...label, AGENT_STATE_NAMES[displayState(target.agent)], phase, pluralize(entry.total, "tool call")].filter(Boolean).join(", "));
  parts.problem.hidden = !entry.problem;
  setText(parts.problem, entry.problem);
  const live = ide.position === null;
  parts.mode.className = `ide-mode ${live ? "is-live" : "is-replay"}`;
  parts.mode.replaceChildren();
  if (live) parts.mode.append(makeElement("span", "ide-live-dot"), document.createTextNode(isLiveRun(target.run) && target.agent.state === "running" ? "Live" : "Latest"));
  else parts.mode.append(ideButton("ghost small", "live", "Replay: back to latest", "Show the newest call (End)"));
}

/* ---------- the middle pane ---------- */

function paneTitle(text, actions, hover = "") {
  setText(ide.parts.mainTitle, text);
  ide.parts.mainTitle.title = hover;
  ide.parts.mainActions.replaceChildren(...actions);
}

function paneMessage(text) {
  ide.parts.mainBody.replaceChildren(makeElement("p", "muted ide-empty", text));
}

// The git entry of a file in the pane of the Files list: git paths start at the repository root, these at the session folder.
function gitEntryOf(path) {
  const session = codeSession();
  if (!changes.data || !changes.data.root || !session) return null;
  const full = path.startsWith("/") ? path : `${session.cwd}/${path}`;
  return changes.data.files.find((entry) => `${changes.data.root}/${entry.path}` === full) || null;
}

// A file that the agent changed without reading it here has no lines to replay: git knows what changed.
function hasNothingToReplay(workspace, file) {
  const unplaced = currentHunks(workspace.current, file.path).some((hunk) => !(hunk.placedAt > 0));
  return file.lines.length === 0 || unplaced;
}

function renderFilePane(workspace, path, isNew) {
  const file = workspace.files.get(path);
  if (!file) return paneMessage("This file is not known yet.");
  const entry = hasNothingToReplay(workspace, file) ? gitEntryOf(path) : null;
  if (entry) return renderGitPane(entry.path);
  const away = path !== workspace.callPath && workspace.callPath;
  paneTitle(fileNameOf(path), away ? [ideButton("ide-follow", "follow-call", "Follow the agent", "Go back to the file of the current call")] : [], path);
  const rows = editorRows(workspace, file);
  const body = ide.parts.mainBody;
  body.replaceChildren(...rows);
  body.dataset.kind = "file";
  body.dataset.path = path;
  animateRows(rows, isNew);
  const target = path === workspace.callPath ? focusRow(workspace, rows) : null;
  body.scrollTop = target ? Math.max(0, target.offsetTop - body.clientHeight / 3) : 0;
}

function renderCommandPane(events, seq, isNew) {
  const event = events.find((candidate) => candidate.seq === seq);
  if (!event) return paneMessage("This command is not known yet.");
  paneTitle(`$ ${(event.command || "").split("\n")[0]}`, [ideButton("ghost small", "comment-command", "Comment", "Leave a note on this command for the agent")]);
  const block = terminalBlock(event, true);
  ide.parts.mainBody.replaceChildren(block);
  ide.parts.mainBody.dataset.kind = "command";
  ide.parts.mainBody.dataset.path = "";
  if (isNew && !REDUCED_MOTION.matches) block.classList.add("is-arriving");
}

function renderGitPane(path) {
  const file = changes.data && changes.data.files.find((entry) => entry.path === path);
  if (!file) return paneMessage("This file has no uncommitted changes now.");
  const pane = changesDiffPane(file);
  pane.querySelector(".chg-diff-head").remove();
  const renamed = file.oldPath && file.status === "R";
  paneTitle(renamed ? `${fileNameOf(file.oldPath)} → ${fileNameOf(file.path)}` : fileNameOf(file.path), [], renamed ? `${file.oldPath} → ${file.path}` : file.path);
  ide.parts.mainBody.replaceChildren(pane);
  ide.parts.mainBody.dataset.kind = "git";
  ide.parts.mainBody.dataset.path = path;
}

function renderCodePane(workspace, events, pick, isNew) {
  if (!pick) {
    paneTitle("", []);
    return paneMessage("Nothing to show yet. Pick a file or a command, or wait for the agent.");
  }
  if (pick.type === "file") renderFilePane(workspace, pick.path, isNew);
  else if (pick.type === "command") renderCommandPane(events, pick.seq, isNew);
  else renderGitPane(pick.path);
  decorateComments();
}

/* ---------- rendering ---------- */

function changeSignature() {
  return JSON.stringify([changes.error, changes.data, commentState.version]);
}

function renderIde() {
  if (!ide.open) return;
  const target = ideTarget();
  if (!target) return renderCodeEmpty();
  if (!ide.parts.root) buildIdeFrame();
  if (target.key !== ide.key) {
    ide.key = target.key;
    ide.position = null;
    ide.pick = null;
    restartActivityPolling();
  }
  const entry = ideCacheFor(target.key);
  const events = entry.events;
  const index = currentIndex(events);
  const session = codeSession();
  const cwd = session ? session.cwd : "";
  const workspace = replayEvents(events, cwd, index);
  workspace.callPath = workspace.active;
  const pick = effectivePick(workspace, events, index);
  if (pick && pick.type === "file" && workspace.files.has(pick.path)) workspace.active = pick.path;
  const finished = events.slice(0, index + 1).filter((event) => event.done).length;
  const callKey = `${target.key}#${index >= 0 ? events[index].seq : -1}#${finished}`;
  const shownKey = `${callKey}#${pickKey(pick)}#${changeSignature()}`;
  const isNew = callKey !== ide.callKey;
  ide.callKey = callKey;
  renderCodeHeadParts(target, entry);
  renderFeed(events, index, cwd);
  if (shownKey === ide.shownKey || ide.composer) return;
  ide.shownKey = shownKey;
  renderCodeLists(workspace, events, index, pick);
  renderCodePane(workspace, events, pick, isNew);
  renderCommentList();
}

function renderCodeEmpty() {
  if (!ide.parts.root) buildIdeFrame();
  ide.parts.mainBody.replaceChildren(makeElement("p", "muted ide-empty", "This session has no agent activity to show."));
  ide.shownKey = "";
}

/* ---------- opening, closing and input ---------- */

function isIdeOpen() {
  return ide.open;
}

function openIde() {
  showSessionTab("code");
}

// Called by the tab strip when the Code tab shows. It follows the run of the selected session.
function activateIde() {
  const session = changesSession();
  const run = session && Object.values(workflows.snapshot.runs).find((candidate) => !isAgentRun(candidate.runId) && sessionOfRun(candidate) === session);
  if (run && !isAgentRun(run.runId) && !ide.keepRun && run.runId !== workflows.focusRunId) focusRun(run.runId);
  ide.keepRun = false;
  if (!ide.parts.root) buildIdeFrame();
  ide.open = true;
  ide.shownKey = "";
  ide.callKey = "";
  ide.clock = setInterval(renderRunningClock, 1000);
  loadComments();
  renderIde();
}

function closeIde() {
  ide.open = false;
  ide.key = null;
  ide.composer = null;
  ide.generation += 1;
  clearTimeout(ide.timer);
  clearInterval(ide.clock);
}

function renderRunningClock() {
  for (const line of element("wf-ide").querySelectorAll(".ide-running")) {
    const block = line.closest(".ide-block");
    const event = block && ideCacheFor(ide.key).events.find((candidate) => String(candidate.seq) === block.dataset.seq);
    if (event && !event.done) line.textContent = `running ${formatMilliseconds(Date.now() - (event.at || Date.now()))}`;
  }
}

function currentEvents() {
  return ide.key ? ideCacheFor(ide.key).events : [];
}

function pickAndRender(pick) {
  ide.pick = pick;
  renderIde();
}

function handleIdeClick(event) {
  const target = event.target.closest("[data-ide-action]");
  if (!target) return handleLineClick(event);
  const action = target.dataset.ideAction;
  if (action === "live") goLive();
  else if (action === "jump") jumpTo(Number(target.dataset.seq));
  else if (action === "file-filter") setFileFilter(target.dataset.filter);
  else if (action === "pick-file") pickAndRender(pickItem("file", target.dataset.path));
  else if (action === "pick-command") pickAndRender(pickItem("command", target.dataset.seq));
  else if (action === "pick-git") pickAndRender(pickItem("git", target.dataset.path));
  else if (action === "follow-call") pickAndRender(null);
  else handleCommentAction(action, target);
}

function setFileFilter(value) {
  ide.fileFilter = value;
  ide.shownKey = "";
  renderIde();
}

function handleIdeChange(event) {
  if (event.target.dataset.ideSelect !== "agent") return;
  ide.agentKey = event.target.value;
  renderIde();
}

const IDE_KEYS = {
  ArrowLeft: () => stepBy(currentEvents(), -1),
  ArrowRight: () => stepBy(currentEvents(), 1),
  End: goLive,
};

// Returns true when the key was for the Code tab. workflows.js asks first.
function handleIdeKeys(event) {
  if (!ide.open || isTyping(event)) return false;
  const action = IDE_KEYS[event.key];
  if (!action || event.ctrlKey || event.metaKey || event.altKey) return false;
  event.preventDefault();
  action();
  return true;
}

function startIde() {
  element("wf-ide").addEventListener("click", handleIdeClick);
  element("wf-ide").addEventListener("change", handleIdeChange);
}

startIde();
