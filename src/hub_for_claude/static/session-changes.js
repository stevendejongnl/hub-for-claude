/* Changes: the uncommitted edits in the folder of the one selected session. Read-only, polled while open. */

const CHANGES_POLL_MS = 4000;
const CHANGES_STATUS_WORDS = { A: "added", M: "modified", D: "deleted", R: "renamed" };

const terminal = { key: "" };
const changes = { open: false, key: "", data: null, error: "" };

/* One selected session is the target. With several selected, or none, the one that changed last. */
function changesSession() {
  if (!workflows.snapshot) return null;
  const chosen = workflows.snapshot.sessions.filter((session) => workflows.selected.has(sessionKey(session)));
  const pool = chosen.length ? chosen : workflows.snapshot.sessions;
  return pool.length ? newestSession(pool) : null;
}

function hasCodeTarget() {
  return Boolean(changesSession() || currentRun());
}

/* Called after every card update: the Code tab needs a selected session or a focused run. */
function updateChangesButton() {
  const session = changesSession();
  const button = element("wf-tab-code");
  button.disabled = !hasCodeTarget();
  button.title = hasCodeTarget() ? "Files, commands and git changes of the agent, with comments for it" : "No session to show yet";
  if (!hasCodeTarget() && changes.open) showSessionTab("agents");
  updateTerminalButton(session);
  if (!changes.open) return;
  const shown = codeSession();
  if (shown && sessionKey(shown) !== changes.key) loadChanges();
}

/* The optional Terminal and Send prompt buttons: shown only when a terminal program holds the session. */
function updateTerminalButton(session) {
  const key = session ? sessionKey(session) : "";
  if (key === terminal.key) return;
  terminal.key = key;
  showTerminalButtons(false);
  if (session) checkTerminal(session, key);
}

async function checkTerminal(session, key) {
  try {
    const answer = await api(`/api/workflows/terminal?${changesQuery(session)}`);
    if (terminal.key === key) showTerminalButtons(answer.available, answer.terminal);
  } catch (problem) {
    if (terminal.key === key) showTerminalButtons(false);
  }
}

function showTerminalButtons(available, name) {
  element("wf-terminal").hidden = !available;
  element("wf-prompt").hidden = !available;
  if (available) element("wf-terminal").title = `Bring the ${name} pane of this session forward`;
}

async function onTerminalClick() {
  const session = changesSession();
  if (!session) return;
  try {
    const answer = await post("/api/workflows/terminal", { account: session.account, session: session.sessionId });
    if (!answer.jumped) showMessage("This session is not in a terminal program any more.", true);
  } catch (problem) {
    showMessage(problem.message, true);
  }
}

function changesQuery(session) {
  return new URLSearchParams({ account: session.account, session: session.sessionId });
}

async function loadChanges() {
  const session = codeSession();
  if (!session) return;
  const key = sessionKey(session);
  if (key !== changes.key) Object.assign(changes, { key, data: null, error: "" });
  let result = { data: null, error: "" };
  try {
    result.data = await api(`/api/workflows/changes?${changesQuery(session)}`);
  } catch (problem) {
    result.error = problem.message === "no such session" ? "This session has ended." : problem.message;
  }
  if (!changes.open || changes.key !== key) return;
  Object.assign(changes, result);
  renderIde();
}

function changesMessage(text) {
  return makeElement("p", "chg-empty", text);
}

/* The last part of a path. The full path goes in the hover title. */
function fileNameOf(path) {
  return String(path).slice(String(path).lastIndexOf("/") + 1) || String(path);
}

function changesFileButton(file) {
  const button = makeElement("button", "chg-file");
  button.type = "button";
  button.dataset.path = file.path;
  const status = makeElement("span", `chg-status is-${file.status}`, file.status);
  status.title = CHANGES_STATUS_WORDS[file.status] || "";
  button.title = file.path;
  const name = makeElement("span", "chg-name", fileNameOf(file.path));
  const counts = makeElement("span", "chg-counts");
  counts.append(makeElement("span", "chg-plus", file.additions ? `+${file.additions}` : ""), makeElement("span", "chg-minus", file.deletions ? `−${file.deletions}` : ""));
  button.append(status, name, counts);
  return button;
}

function changesDiffLine(text, number) {
  const kind = text.startsWith("+") ? "add" : text.startsWith("-") ? "del" : text.startsWith("@@") ? "hunk" : "ctx";
  const line = makeElement("div", `chg-line is-${kind}`, text || " ");
  if (number !== null && kind !== "del" && kind !== "hunk") line.dataset.line = String(number);
  return line;
}

/* The line of the new file that a diff line stands for: the hunk header gives the start, deleted lines do not count. */
function changesDiffLines(file) {
  const lines = file.diff.split("\n");
  const first = lines.findIndex((line) => line.startsWith("@@"));
  if (first < 0) return [];
  let number = 0;
  return lines.slice(first).filter((line, index, all) => line !== "" || index < all.length - 1).map((text) => {
    const header = /^@@ -\d+(?:,\d+)? \+(\d+)/.exec(text);
    if (header) number = Number(header[1]);
    const shown = changesDiffLine(text, header || text.startsWith("-") ? null : number);
    if (!header && !text.startsWith("-")) number += 1;
    return shown;
  });
}

function changesDiffNote(file) {
  if (file.binary) return "A binary file: no lines to show.";
  if (file.diff === "The content of this file is not shown.") return file.diff;
  if (file.truncated && !file.diff) return "A large new file: not shown.";
  if (file.status === "R" && file.additions + file.deletions === 0) return `Renamed from ${file.oldPath}, with no other change.`;
  return file.diff ? "" : "No line changes.";
}

function changesDiffPane(file) {
  const pane = makeElement("div", "chg-diff");
  const head = makeElement("div", "chg-diff-head", file.oldPath && file.status === "R" ? `${file.oldPath} → ${file.path}` : file.path);
  const lines = changesDiffLines(file);
  const note = changesDiffNote(file);
  const body = makeElement("div", "chg-lines");
  body.append(...lines);
  pane.append(head, ...(note && !lines.length ? [changesMessage(note)] : [body]));
  if (file.truncated && lines.length) pane.append(changesMessage("The diff is cut here because the file is large."));
  return pane;
}

function openChanges() {
  changes.open = true;
  loadChanges();
}

function closeChanges() {
  changes.open = false;
  changes.key = "";
}

function pollChanges() {
  if (!changes.open || document.hidden || element("workflows-view").hidden) return;
  loadChanges();
  loadComments();
}

function startChanges() {
  element("wf-terminal").addEventListener("click", onTerminalClick);
  setInterval(pollChanges, CHANGES_POLL_MS);
}

startChanges();
