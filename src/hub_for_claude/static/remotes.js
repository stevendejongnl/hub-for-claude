"use strict";

// Remotes on the Sessions page: Claude Code sessions on other computers that have Remote Control on.
// The server asks claude.ai. This file draws the machines and sends the name, enable and forget buttons.
// Loaded after task-board.js. The rail badge counts remote sessions that wait for you.

const REMOTE_POLL_MS = 60000;
const REMOTE_BUCKET_WORDS = { working: "Working", blocked: "Needs you", completed: "Idle" };
const remoteUi = { loaded: false, machines: [], errors: [], editing: "", key: "" };

async function refreshRemotes(refresh = false) {
  try {
    const answer = await api(`/api/remotes${refresh ? "?refresh=1" : ""}`);
    Object.assign(remoteUi, { machines: answer.machines, errors: answer.errors });
  } catch (problem) {
    if (!remoteUi.loaded) element("wf-remote-list").replaceChildren();
    return;
  }
  remoteUi.loaded = true;
  renderRemotes();
}

function remoteName(machine) {
  return machine.label || `Unnamed machine ${machine.machineId.slice(0, 8)}`;
}

function remoteContext(session) {
  if (!session.contextMax) return "";
  return `${Math.round((session.contextUsed / session.contextMax) * 100)}% context`;
}

function remoteSessionDetails(session) {
  const parts = [session.account, session.branch, remoteContext(session), session.connected ? "" : "offline"];
  return parts.filter(Boolean).join("  ");
}

function remotePromptForm(machineId, session) {
  const form = makeElement("form", "remote-prompt-form");
  const input = makeElement("input");
  input.placeholder = "Type a prompt into this session";
  input.setAttribute("aria-label", "Prompt for this session");
  input.maxLength = 8000;
  const send = makeElement("button", "ghost", "Send");
  send.type = "submit";
  form.dataset.machine = machineId;
  form.dataset.session = session.id;
  form.append(input, send);
  return form;
}

function remoteTerminalButton(machineId, session) {
  const button = makeElement("button", "ghost", "Terminal");
  button.type = "button";
  button.title = `Open a terminal on this computer that attaches to screen session ${session.screen} over ssh`;
  button.dataset.action = "terminal";
  button.dataset.machine = machineId;
  button.dataset.session = session.id;
  return button;
}

function remoteSessionRow(session, machineId) {
  const row = makeElement("div", "remote-session");
  const word = REMOTE_BUCKET_WORDS[session.bucket] || session.bucket;
  const head = makeElement("div", "remote-session-head");
  head.append(makeElement("strong", "remote-session-title", session.title), makeElement("span", `task-status is-${session.bucket}`, session.connected ? word : "Offline"));
  if (session.screen) head.append(remoteTerminalButton(machineId, session));
  if (session.url) head.append(remoteOpenButton(session.url));
  row.append(head);
  if (session.statusLine) row.append(makeElement("p", "remote-status-line", session.statusLine));
  row.append(makeElement("span", "task-meta mono", remoteSessionDetails(session)));
  if (session.screen) row.append(remotePromptForm(machineId, session));
  return row;
}

function remoteOpenButton(url) {
  const open = makeElement("button", "ghost", "Open");
  open.type = "button";
  open.title = "Open this session on claude.ai";
  open.dataset.action = "open";
  open.dataset.url = url;
  return open;
}

function remoteButton(text, action, machine, title) {
  const button = makeElement("button", "ghost", text);
  button.type = "button";
  button.title = title;
  button.dataset.action = action;
  button.dataset.machine = machine.machineId;
  return button;
}

function remoteNameForm(machine) {
  const form = makeElement("form", "remote-name-form");
  const input = makeElement("input");
  input.value = machine.label;
  input.maxLength = 60;
  input.placeholder = "Name this machine, for example Proxmox VM";
  input.setAttribute("aria-label", "Name of the machine");
  input.dataset.machine = machine.machineId;
  const save = makeElement("button", "primary", "Save");
  save.type = "submit";
  form.append(input, save);
  return form;
}

function remoteButtons(machine) {
  if (!machine.known || machine.kind === "ssh") return [];
  const rename = machine.label ? "Rename" : "Name";
  const buttons = [remoteButton(rename, "name", machine, "Give this machine a name you recognise")];
  buttons.push(remoteButton(machine.enabled ? "Hide" : "Show", "toggle", machine, "Hide or show the sessions of this machine"));
  buttons.push(remoteButton("Forget", "forget", machine, "Forget the name. The sessions stay on claude.ai."));
  return buttons;
}

function remoteCard(machine) {
  const card = makeElement("div", "task-card remote-card");
  const head = makeElement("div", "task-head");
  const count = `${machine.sessionCount} session${machine.sessionCount === 1 ? "" : "s"}`;
  const where = machine.kind === "ssh" ? `ssh ${machine.host}, ` : "";
  head.append(makeElement("strong", machine.label ? "task-title" : "task-title muted", remoteName(machine)), makeElement("span", "muted small", `${where}${machine.enabled ? count : `${count}, hidden`}`));
  head.append(...remoteButtons(machine));
  card.append(head);
  if (remoteUi.editing === machine.machineId || !machine.known) card.append(remoteNameForm(machine));
  card.append(...machine.sessions.map((session) => remoteSessionRow(session, machine.machineId)));
  return card;
}

function remoteErrorLine(problem) {
  return makeElement("p", "task-error", `${problem.account}: ${problem.message}`);
}

function renderRemoteBadge() {
  const sessions = remoteUi.machines.flatMap((machine) => machine.sessions);
  const waiting = sessions.filter((session) => session.bucket === "blocked" && session.connected).length;
  const badge = element("remotes-count");
  badge.hidden = waiting === 0;
  setText(badge, String(waiting));
}

function renderRemotes() {
  const key = JSON.stringify([remoteUi.machines, remoteUi.errors, remoteUi.editing]);
  element("wf-remotes-empty").hidden = remoteUi.machines.length > 0 || remoteUi.errors.length > 0 || !remoteUi.loaded;
  renderRemoteBadge();
  if (key === remoteUi.key) return;
  remoteUi.key = key;
  const active = remoteUi.machines.filter((machine) => machine.enabled).length;
  setText(element("wf-remotes-count"), `${active} machine${active === 1 ? "" : "s"}`);
  fillContent("wf-remote-list", [...remoteUi.errors.map(remoteErrorLine), ...remoteUi.machines.map(remoteCard)]);
}

async function openRemoteSession(url) {
  try {
    await post("/api/open-url", { url });
  } catch (problem) {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

async function saveRemote(machineId, label, enabled) {
  const answer = await post("/api/remotes", { machineId, label, enabled });
  Object.assign(remoteUi, { machines: answer.machines, errors: answer.errors, editing: "" });
  renderRemotes();
}

async function forgetRemote(machineId) {
  const answer = await post("/api/remotes/forget", { machineId });
  Object.assign(remoteUi, { machines: answer.machines, errors: answer.errors, editing: "" });
  renderRemotes();
}

async function runRemoteAction(button) {
  const { action, machine, url, session } = button.dataset;
  const found = remoteUi.machines.find((item) => item.machineId === machine);
  if (action === "open") return openRemoteSession(url);
  if (action === "terminal") return openRemoteTerminal(machine, session);
  if (action === "name") {
    remoteUi.editing = machine;
    return renderRemotes();
  }
  if (action === "toggle") return saveRemote(machine, found.label, !found.enabled);
  return forgetRemote(machine);
}

async function onRemoteClick(event) {
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  try {
    await runRemoteAction(button);
  } catch (problem) {
    showMessage(problem.message, true);
  }
}

async function openRemoteTerminal(machineId, sessionId) {
  const answer = await post("/api/remotes/terminal", { machineId, sessionId });
  showMessage(answer.opened ? `Opened in ${answer.terminal}` : "The terminal program did not open the session", !answer.opened);
}

async function sendRemotePrompt(form) {
  const input = form.querySelector("input");
  const text = input.value.trim();
  if (!text) return;
  const answer = await post("/api/remotes/prompt", { machineId: form.dataset.machine, sessionId: form.dataset.session, text });
  if (answer.sent) input.value = "";
  showMessage(answer.sent ? "Prompt sent" : "The prompt could not be sent over ssh", !answer.sent);
}

async function onRemoteSubmit(event) {
  event.preventDefault();
  if (event.target.classList.contains("remote-prompt-form")) {
    try {
      await sendRemotePrompt(event.target);
    } catch (problem) {
      showMessage(problem.message, true);
    }
    return;
  }
  const input = event.target.querySelector("input");
  const found = remoteUi.machines.find((item) => item.machineId === input.dataset.machine);
  try {
    await saveRemote(input.dataset.machine, input.value, found ? found.enabled : true);
  } catch (problem) {
    showMessage(problem.message, true);
  }
}

function pollRemotes() {
  if (document.hidden) return;
  if (document.activeElement && document.activeElement.closest("#wf-remote-list")) return;
  refreshRemotes();
}

function startRemotes() {
  const list = element("wf-remote-list");
  list.addEventListener("click", onRemoteClick);
  list.addEventListener("submit", onRemoteSubmit);
  element("wf-remotes-refresh").addEventListener("click", () => refreshRemotes(true));
  element("tab-remotes").addEventListener("click", () => refreshRemotes());
  fillSkeleton("wf-remote-list", 2, taskSkeleton);
  setInterval(pollRemotes, REMOTE_POLL_MS);
  refreshRemotes();
}

startRemotes();
