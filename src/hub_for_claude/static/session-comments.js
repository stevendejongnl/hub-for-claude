/* Review comments: a note on a diff line or on a command, kept for the agent to read through the MCP server. */

const commentState = { key: "", list: [], version: 0 };

function commentBody(session, fields) {
  return { account: session.account, session: session.sessionId, ...fields };
}

function setComments(list) {
  const signature = JSON.stringify(list);
  if (signature === JSON.stringify(commentState.list)) return;
  commentState.list = list;
  commentState.version += 1;
}

async function loadComments() {
  const session = codeSession();
  if (!session) return;
  const key = sessionKey(session);
  if (key !== commentState.key) Object.assign(commentState, { key, list: [], version: commentState.version + 1 });
  try {
    const list = await api(`/api/workflows/comments?${changesQuery(session)}`);
    if (commentState.key === key) setComments(list);
  } catch (problem) {
    if (commentState.key === key) setComments([]);
  }
  renderIde();
}

function openComments() {
  return commentState.list.filter((entry) => !entry.resolved);
}

async function sendComment(fields) {
  const session = codeSession();
  if (!session) return;
  try {
    await post("/api/workflows/comments", commentBody(session, fields));
    ide.composer = null;
    await loadComments();
  } catch (problem) {
    showMessage(problem.message, true);
  }
}

function commentFields(kind, path, line, context) {
  const target = ideTarget();
  return { kind, path, line, context: context.slice(0, 600), agent: target ? target.agent.label : "" };
}

/* ---------- the note under a line ---------- */

function commentNote(entry) {
  const note = makeElement("div", "cm-note");
  note.dataset.commentId = entry.id;
  const actions = makeElement("span", "cm-actions");
  actions.append(commentButton("resolve", "Done", "Mark this comment as done"), commentButton("remove", "Delete", "Delete this comment"));
  note.append(makeElement("span", "cm-text", entry.text), actions);
  return note;
}

function commentButton(action, text, title) {
  const button = makeElement("button", "ghost small", text);
  button.type = "button";
  button.dataset.ideAction = `comment-${action}`;
  button.title = title;
  return button;
}

function noteAnchor(body, entry) {
  if (entry.kind === "command") return body.querySelector(".ide-block");
  const rows = [...body.querySelectorAll("[data-line]")].filter((row) => row.dataset.line === String(entry.line));
  return rows[rows.length - 1] || null;
}

function notesForPane(body) {
  const kind = body.dataset.kind;
  const path = body.dataset.path;
  return openComments().filter((entry) => (kind === "command" ? entry.kind === "command" && entry.context === commandText(body) : entry.kind === "diff" && entry.path === path));
}

function commandText(body) {
  const target = ide.parts.mainTitle.textContent;
  return target.startsWith("$ ") ? target.slice(2) : target;
}

/* Called after the middle pane draws: put each open comment under its line or command. */
function decorateComments() {
  const body = ide.parts.mainBody;
  for (const entry of notesForPane(body)) {
    const anchor = noteAnchor(body, entry);
    if (anchor) anchor.after(commentNote(entry));
  }
}

/* ---------- writing a comment ---------- */

function composer(fields) {
  const box = makeElement("div", "cm-compose");
  const text = makeElement("textarea");
  text.rows = 2;
  text.placeholder = "A note for the agent. It reads this when it checks Hub for Claude.";
  text.maxLength = 2000;
  const save = makeElement("button", "primary small", "Save comment");
  save.type = "button";
  save.dataset.ideAction = "comment-save";
  const cancel = makeElement("button", "ghost small", "Cancel");
  cancel.type = "button";
  cancel.dataset.ideAction = "comment-cancel";
  const actions = makeElement("div", "cm-actions");
  actions.append(cancel, save);
  box.append(text, actions);
  box.fields = fields;
  return box;
}

function openComposer(anchor, fields) {
  closeComposer();
  const box = composer(fields);
  anchor.after(box);
  ide.composer = box;
  box.querySelector("textarea").focus();
}

function closeComposer() {
  if (ide.composer) ide.composer.remove();
  ide.composer = null;
}

function lineContext(row) {
  const code = row.querySelector(".ide-code");
  return (code ? code.textContent : row.textContent).trim();
}

/* A click on a line (without selecting text) opens the box under it. */
function handleLineClick(event) {
  const row = event.target.closest("[data-line]");
  if (!row || event.target.closest(".cm-note, .cm-compose") || !window.getSelection().isCollapsed) return;
  const body = ide.parts.mainBody;
  if (body.dataset.kind !== "file" && body.dataset.kind !== "git") return;
  if (row.classList.contains("is-hunk")) return;
  openComposer(row, commentFields("diff", body.dataset.path, Number(row.dataset.line), lineContext(row)));
}

function commentOnCommand() {
  const block = ide.parts.mainBody.querySelector(".ide-block");
  const event = block && currentEvents().find((candidate) => String(candidate.seq) === block.dataset.seq);
  if (event) openComposer(block, commentFields("command", "", null, event.command || ""));
}

function resolveByNote(target, action) {
  const note = target.closest("[data-comment-id]");
  const session = codeSession();
  if (!note || !session) return;
  post("/api/workflows/comments", commentBody(session, { action, id: note.dataset.commentId })).then(loadComments, (problem) => showMessage(problem.message, true));
}

function handleCommentAction(action, target) {
  if (action === "comment-command") commentOnCommand();
  else if (action === "comment-cancel") closeComposer();
  else if (action === "comment-resolve") resolveByNote(target, "resolve");
  else if (action === "comment-remove") resolveByNote(target, "remove");
  else if (action === "comment-save") saveComposer();
}

function saveComposer() {
  const box = ide.composer;
  const text = box ? box.querySelector("textarea").value.trim() : "";
  if (!text) return;
  sendComment({ ...box.fields, text });
}

/* ---------- the list of open comments ---------- */

function placeLabel(text, hover) {
  const label = makeElement("span", "cm-place mono", text);
  label.title = hover;
  return label;
}

function commentListItem(entry) {
  const item = makeElement("div", "cm-item");
  item.dataset.commentId = entry.id;
  const isCommand = entry.kind === "command";
  const place = isCommand ? `$ ${entry.context.split("\n")[0]}` : `${fileNameOf(entry.path)}:${entry.line}`;
  const actions = makeElement("span", "cm-actions");
  actions.append(commentButton("resolve", "Done", "Mark this comment as done"), commentButton("remove", "Delete", "Delete this comment"));
  item.append(placeLabel(place, isCommand ? entry.context : `${entry.path}:${entry.line}`), makeElement("span", "cm-text", entry.text), actions);
  return item;
}

function renderCommentList() {
  const entry = ide.parts.sections.comments;
  fillSection(entry, openComments().map(commentListItem), "No comments. Click a line or a command to add one.", openComments().length);
}
