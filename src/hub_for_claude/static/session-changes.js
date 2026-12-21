/* Changes: the uncommitted edits in the folder of the one selected session. Read-only, polled while open. */

const CHANGES_POLL_MS = 4000;
const CHANGES_STATUS_WORDS = { A: "added", M: "modified", D: "deleted", R: "renamed" };

const terminal = { key: "" };
const changes = { open: false, key: "", data: null, error: "", path: "", signature: "" };

function changesSession() {
  if (!workflows.snapshot || workflows.selected.size !== 1) return null;
  const [key] = workflows.selected;
  return workflows.snapshot.sessions.find((session) => sessionKey(session) === key) || null;
}

/* Called after every card update: the button follows the selection, and an open panel follows it too. */
function updateChangesButton() {
  const session = changesSession();
  const button = element("wf-changes");
  button.disabled = !session;
  button.title = session ? "Show what this session changed in its folder" : "Select one session to see what it changed";
  updateTerminalButton(session);
  if (!changes.open) return;
  if (!session) return closeChanges();
  if (sessionKey(session) !== changes.key) loadChanges();
}

/* The optional Terminal button: shown only when the session runs in a tmux pane. */
function updateTerminalButton(session) {
  const key = session ? sessionKey(session) : "";
  if (key === terminal.key) return;
  terminal.key = key;
  element("wf-terminal").hidden = true;
  if (session) checkTerminal(session, key);
}

async function checkTerminal(session, key) {
  try {
    const answer = await api(`/api/workflows/terminal?${changesQuery(session)}`);
    if (terminal.key === key) element("wf-terminal").hidden = !answer.available;
  } catch (problem) {
    if (terminal.key === key) element("wf-terminal").hidden = true;
  }
}

async function onTerminalClick() {
  const session = changesSession();
  if (!session) return;
  try {
    const answer = await post("/api/workflows/terminal", { account: session.account, session: session.sessionId });
    if (!answer.jumped) showMessage("This session is not in a tmux pane any more.", true);
  } catch (problem) {
    showMessage(problem.message, true);
  }
}

function changesQuery(session) {
  return new URLSearchParams({ account: session.account, session: session.sessionId });
}

async function loadChanges() {
  const session = changesSession();
  if (!session) return closeChanges();
  const key = sessionKey(session);
  if (key !== changes.key) Object.assign(changes, { key, data: null, error: "", path: "", signature: "" });
  let result = { data: null, error: "" };
  try {
    result.data = await api(`/api/workflows/changes?${changesQuery(session)}`);
  } catch (problem) {
    result.error = problem.message === "no such session" ? "This session has ended." : problem.message;
  }
  if (!changes.open || changes.key !== key) return;
  Object.assign(changes, result);
  renderChanges(session);
}

function changesTotals(files) {
  const added = files.reduce((sum, file) => sum + file.additions, 0);
  const removed = files.reduce((sum, file) => sum + file.deletions, 0);
  return { added, removed };
}

function changesMessage(text) {
  return makeElement("p", "chg-empty", text);
}

function changesFileButton(file) {
  const button = makeElement("button", "chg-file");
  button.type = "button";
  button.dataset.path = file.path;
  button.setAttribute("aria-pressed", String(file.path === changes.path));
  const status = makeElement("span", `chg-status is-${file.status}`, file.status);
  status.title = CHANGES_STATUS_WORDS[file.status] || "";
  const slash = file.path.lastIndexOf("/");
  const name = makeElement("span", "chg-name");
  name.append(makeElement("span", "chg-folder", slash >= 0 ? file.path.slice(0, slash + 1) : ""), file.path.slice(slash + 1));
  const counts = makeElement("span", "chg-counts");
  counts.append(makeElement("span", "chg-plus", file.additions ? `+${file.additions}` : ""), makeElement("span", "chg-minus", file.deletions ? `−${file.deletions}` : ""));
  button.append(status, name, counts);
  return button;
}

function changesDiffLine(text) {
  const kind = text.startsWith("+") ? "add" : text.startsWith("-") ? "del" : text.startsWith("@@") ? "hunk" : "ctx";
  return makeElement("div", `chg-line is-${kind}`, text || " ");
}

function changesDiffLines(file) {
  const lines = file.diff.split("\n");
  const first = lines.findIndex((line) => line.startsWith("@@"));
  if (first < 0) return [];
  return lines.slice(first).filter((line, index, all) => line !== "" || index < all.length - 1).map(changesDiffLine);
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

function changesHeadText(data, session) {
  const { added, removed } = changesTotals(data.files);
  const where = [session.project, data.branch].filter(Boolean).join(" · ");
  const total = data.files.length ? ` · ${pluralize(data.files.length + data.omitted, "file")}, +${added} −${removed}` : "";
  return where + total;
}

function chooseChangesFile() {
  const files = changes.data ? changes.data.files : [];
  if (files.length && !files.some((file) => file.path === changes.path)) changes.path = files[0].path;
}

function changesBody(data, session) {
  if (!data.repository) return [changesMessage("This folder is not a git repository, so there is nothing to compare with.")];
  if (!data.files.length) return [changesMessage("No uncommitted changes in this folder.")];
  const file = data.files.find((entry) => entry.path === changes.path);
  const list = makeElement("div", "chg-list");
  list.append(...data.files.map(changesFileButton));
  if (data.omitted) list.append(changesMessage(`${pluralize(data.omitted, "more file")} not shown.`));
  return [list, changesDiffPane(file)];
}

function renderChanges(session) {
  chooseChangesFile();
  const signature = JSON.stringify([changes.error, changes.data, changes.path, session.project]);
  if (signature === changes.signature) return;
  changes.signature = signature;
  const panel = element("wf-changes-panel");
  panel.hidden = false;
  setText(element("wf-changes-where"), changes.data ? changesHeadText(changes.data, session) : "");
  const body = element("wf-changes-body");
  const keep = body.querySelector(".chg-lines");
  const scroll = keep ? keep.scrollTop : 0;
  body.replaceChildren(...(changes.error ? [changesMessage(changes.error)] : changes.data ? changesBody(changes.data, session) : []));
  const lines = body.querySelector(".chg-lines");
  if (lines) lines.scrollTop = scroll;
}

function openChanges() {
  if (!changesSession()) return;
  changes.open = true;
  loadChanges();
  element("wf-changes-panel").hidden = false;
  element("wf-changes-panel").scrollIntoView({ behavior: REDUCED_MOTION.matches ? "auto" : "smooth", block: "start" });
}

function closeChanges() {
  changes.open = false;
  changes.key = "";
  changes.signature = "";
  element("wf-changes-panel").hidden = true;
}

function onChangesBodyClick(event) {
  const button = event.target.closest(".chg-file");
  if (!button) return;
  changes.path = button.dataset.path;
  const session = changesSession();
  if (session) renderChanges(session);
}

function pollChanges() {
  if (changes.open && !document.hidden && !element("workflows-view").hidden) loadChanges();
}

function startChanges() {
  element("wf-changes").addEventListener("click", openChanges);
  element("wf-terminal").addEventListener("click", onTerminalClick);
  element("wf-changes-close").addEventListener("click", closeChanges);
  element("wf-changes-body").addEventListener("click", onChangesBodyClick);
  setInterval(pollChanges, CHANGES_POLL_MS);
}

startChanges();
